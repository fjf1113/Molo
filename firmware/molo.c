/*
 * Molo (默录) additions to the Omi DevKit 1 firmware:
 *
 *  1. LE Secure Connections encryption, one active phone at a time
 *     - All audio/control/DFU GATT characteristics require an encrypted link.
 *     - Only one connection at a time (CONFIG_BT_MAX_CONN=1). Up to CONFIG_BT_MAX_PAIRED
 *       phones are remembered; a new one replaces the least recently used.
 *     - Unencrypted connections are dropped after a timeout.
 *     - Writing 0x01 to the control characteristic forgets all bonded phones.
 *
 *  2. Per-device Molo identity
 *     - Name "Molo-XXXX": XXXX = last 2 bytes of the chip's fixed BLE address.
 *     - Manufacturer data (company 0xFFFF):
 *         [0] 0x4D 'M'  [1] proto<<4 | flags  [2..4] last 3 address bytes
 */
#include "molo.h"

#include <stdio.h>
#include <string.h>
#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/bluetooth/hci.h>
#include <zephyr/kernel.h>
#include <zephyr/init.h>
#include <zephyr/sys/printk.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/settings/settings.h>

#define MLOG(fmt, ...) printk("[molo] " fmt "\n", ##__VA_ARGS__)

#define MOLO_PROTO 1
#define MOLO_SECURE_TIMEOUT_OWNED_MS 5000   /* known phone encrypts immediately */
#define MOLO_SECURE_TIMEOUT_NEW_MS 60000    /* first pairing waits for iOS "Pair" tap */

/* ---------- USB serial: status line + 1200/2400 baud touch into bootloader ---------- */
#define DFU_MAGIC_SERIAL_ONLY_RESET 0x4e
#define DFU_MAGIC_OTA_RESET 0xa8

static void baud_check(struct k_work *w);
static K_WORK_DELAYABLE_DEFINE(baud_work, baud_check);

static void baud_check(struct k_work *w)
{
    const struct device *dev = DEVICE_DT_GET(DT_CHOSEN(zephyr_console));
    static bool was_open;
    uint32_t baud = 0, dtr = 0;
    if (device_is_ready(dev)) {
        if (uart_line_ctrl_get(dev, UART_LINE_CTRL_BAUD_RATE, &baud) == 0 && (baud == 1200 || baud == 2400)) {
            MLOG("%u baud touch: rebooting to %s DFU", (unsigned) baud, baud == 1200 ? "serial" : "Bluetooth");
            k_busy_wait(50000);
            NRF_POWER->GPREGRET = baud == 1200 ? DFU_MAGIC_SERIAL_ONLY_RESET : DFU_MAGIC_OTA_RESET;
            NVIC_SystemReset();
        }
        uart_line_ctrl_get(dev, UART_LINE_CTRL_DTR, &dtr);
        if (dtr && !was_open) {
            molo_boot_report();
        }
        was_open = dtr;
    }
    k_work_reschedule(&baud_work, K_MSEC(300));
}

static int baud_init(void)
{
    k_work_schedule(&baud_work, K_MSEC(500));
    return 0;
}
SYS_INIT(baud_init, APPLICATION, 99);

/* ---------- owner state ---------- */

static void count_bond(const struct bt_bond_info *info, void *data)
{
    (*(int *) data)++;
}

static bool has_owner(void)
{
    int n = 0;
    bt_foreach_bond(BT_ID_DEFAULT, count_bond, &n);
    return n > 0;
}

/* ---------- advertising ---------- */

static char dev_name[CONFIG_BT_DEVICE_NAME_MAX + 1] = "Molo";
static uint8_t addr_tail[3];
static uint8_t mfg[2 + 5];

static const uint8_t audio_uuid[16] = {BT_UUID_128_ENCODE(0x19B10000, 0xE8F2, 0x537E, 0x4F6C, 0xD104768A1214)};
static const uint8_t dfu_uuid[16] = {BT_UUID_128_ENCODE(0x00001530, 0x1212, 0xEFDE, 0x1523, 0x785FEABCD123)};

static struct bt_data ad[] = {
    BT_DATA_BYTES(BT_DATA_FLAGS, (BT_LE_AD_GENERAL | BT_LE_AD_NO_BREDR)),
    BT_DATA(BT_DATA_UUID128_ALL, audio_uuid, sizeof(audio_uuid)),
    BT_DATA(BT_DATA_MANUFACTURER_DATA, mfg, sizeof(mfg)),
};
static struct bt_data sd[] = {
    BT_DATA(BT_DATA_NAME_COMPLETE, dev_name, 0),
    BT_DATA(BT_DATA_UUID128_ALL, dfu_uuid, sizeof(dfu_uuid)),
};

static void fill_adv(void)
{
    mfg[0] = 0xFF; /* company id 0xFFFF (little endian) */
    mfg[1] = 0xFF;
    mfg[2] = 0x4D; /* 'M' */
    mfg[3] = (MOLO_PROTO << 4);
    memcpy(&mfg[4], addr_tail, 3);
    sd[0].data_len = strlen(dev_name);
}

int molo_adv_start(void)
{
    fill_adv();
    static const struct bt_le_adv_param param = BT_LE_ADV_PARAM_INIT(
        BT_LE_ADV_OPT_CONNECTABLE | BT_LE_ADV_OPT_USE_IDENTITY, BT_GAP_ADV_FAST_INT_MIN_2, BT_GAP_ADV_FAST_INT_MAX_2, NULL);
    int err = bt_le_adv_start(&param, ad, ARRAY_SIZE(ad), sd, ARRAY_SIZE(sd));
    if (err && err != -EALREADY) {
        MLOG("adv start failed (%d)", err);
    }
    return err == -EALREADY ? 0 : err;
}

static void adv_refresh(struct k_work *w)
{
    fill_adv();
    int err = bt_le_adv_update_data(ad, ARRAY_SIZE(ad), sd, ARRAY_SIZE(sd));
    if (err) {
        molo_adv_start();
    }
}
static K_WORK_DELAYABLE_DEFINE(adv_refresh_work, adv_refresh);

/* ---------- pairing policy ---------- */

static struct k_work_delayable secure_work;

static enum bt_security_err pairing_accept(struct bt_conn *conn, const struct bt_conn_pairing_feat *const feat)
{
    MLOG("pairing request accepted");
    k_work_reschedule(&secure_work, K_MSEC(MOLO_SECURE_TIMEOUT_NEW_MS));
    return BT_SECURITY_ERR_SUCCESS;
}

static void pairing_cancel(struct bt_conn *conn)
{
    MLOG("pairing cancelled");
}

static struct bt_conn_auth_cb auth_cb = {
    .pairing_accept = pairing_accept,
    .cancel = pairing_cancel,
};

static void pairing_complete(struct bt_conn *conn, bool bonded)
{
    MLOG("paired, bonded=%d", bonded);
    k_work_reschedule(&adv_refresh_work, K_MSEC(100));
}

static void pairing_failed(struct bt_conn *conn, enum bt_security_err reason)
{
    MLOG("pairing failed (%d)", reason);
}

static struct bt_conn_auth_info_cb auth_info_cb = {
    .pairing_complete = pairing_complete,
    .pairing_failed = pairing_failed,
};

/* ---------- drop unencrypted connections ---------- */

static struct bt_conn *pending_conn;

static void secure_timeout(struct k_work *w)
{
    if (pending_conn && bt_conn_get_security(pending_conn) < BT_SECURITY_L2) {
        MLOG("link not encrypted in time, disconnecting");
        bt_conn_disconnect(pending_conn, BT_HCI_ERR_AUTH_FAIL);
    }
}
static struct k_work_delayable secure_work = Z_WORK_DELAYABLE_INITIALIZER(secure_timeout);

static void on_connected(struct bt_conn *conn, uint8_t err)
{
    if (err) {
        return;
    }
    if (pending_conn) {
        bt_conn_unref(pending_conn);
    }
    pending_conn = bt_conn_ref(conn);
    bool owned = bt_addr_le_is_bonded(BT_ID_DEFAULT, bt_conn_get_dst(conn));
    k_work_reschedule(&secure_work, K_MSEC(owned ? MOLO_SECURE_TIMEOUT_OWNED_MS : MOLO_SECURE_TIMEOUT_NEW_MS));
}

static void on_disconnected(struct bt_conn *conn, uint8_t reason)
{
    if (pending_conn == conn) {
        k_work_cancel_delayable(&secure_work);
        bt_conn_unref(pending_conn);
        pending_conn = NULL;
    }
    k_work_reschedule(&adv_refresh_work, K_MSEC(200));
}

static void on_security_changed(struct bt_conn *conn, bt_security_t level, enum bt_security_err err)
{
    MLOG("security level %d (err %d)", level, err);
    if (!err && level >= BT_SECURITY_L2 && conn == pending_conn) {
        k_work_cancel_delayable(&secure_work);
    }
}

BT_CONN_CB_DEFINE(molo_conn_cb) = {
    .connected = on_connected,
    .disconnected = on_disconnected,
    .security_changed = on_security_changed,
};

/* ---------- control service ---------- */

static void unbind_all(void)
{
    int err = bt_unpair(BT_ID_DEFAULT, NULL);
    MLOG("all bonds removed (%d)", err);
    k_work_reschedule(&adv_refresh_work, K_MSEC(300));
}

static void unbind_deferred(struct k_work *w)
{
    unbind_all();
}
static K_WORK_DELAYABLE_DEFINE(unbind_work, unbind_deferred);

static ssize_t ctrl_read(struct bt_conn *conn, const struct bt_gatt_attr *attr, void *buf, uint16_t len, uint16_t offset)
{
    uint8_t v[2] = {MOLO_PROTO, 0};
    return bt_gatt_attr_read(conn, attr, buf, len, offset, v, sizeof(v));
}

static ssize_t ctrl_write(struct bt_conn *conn,
                          const struct bt_gatt_attr *attr,
                          const void *buf,
                          uint16_t len,
                          uint16_t offset,
                          uint8_t flags)
{
    if (len < 1) {
        return BT_GATT_ERR(BT_ATT_ERR_INVALID_ATTRIBUTE_LEN);
    }
    switch (((const uint8_t *) buf)[0]) {
    case MOLO_CMD_UNBIND:
        MLOG("app asked to forget all phones");
        k_work_reschedule(&unbind_work, K_MSEC(300));
        return len;
    default:
        return BT_GATT_ERR(BT_ATT_ERR_NOT_SUPPORTED);
    }
}

static struct bt_uuid_128 molo_svc_uuid = BT_UUID_INIT_128(MOLO_SERVICE_UUID);
static struct bt_uuid_128 molo_ctrl_uuid = BT_UUID_INIT_128(MOLO_CONTROL_UUID);

BT_GATT_SERVICE_DEFINE(molo_svc,
                       BT_GATT_PRIMARY_SERVICE(&molo_svc_uuid),
                       BT_GATT_CHARACTERISTIC(&molo_ctrl_uuid.uuid,
                                              BT_GATT_CHRC_READ | BT_GATT_CHRC_WRITE,
                                              BT_GATT_PERM_READ_ENCRYPT | BT_GATT_PERM_WRITE_ENCRYPT,
                                              ctrl_read,
                                              ctrl_write,
                                              NULL), );

/* ---------- called from transport_start() right after bt_enable() ---------- */

int molo_after_bt_enable(void)
{
    int err = settings_subsys_init();
    if (!err) {
        err = settings_load();
    }
    if (err) {
        MLOG("settings init/load failed (%d)", err);
    }

    static bool registered;
    if (!registered) {
        registered = true;
        bt_conn_auth_cb_register(&auth_cb);
        bt_conn_auth_info_cb_register(&auth_info_cb);
    }

    bt_addr_le_t addrs[CONFIG_BT_ID_MAX];
    size_t count = ARRAY_SIZE(addrs);
    bt_id_get(addrs, &count);
    if (count > 0) {
        const uint8_t *a = addrs[0].a.val;
        addr_tail[0] = a[2];
        addr_tail[1] = a[1];
        addr_tail[2] = a[0];
        snprintf(dev_name, sizeof(dev_name), "Molo-%02X%02X", a[1], a[0]);
        bt_set_name(dev_name);
    }

    MLOG("%s, remembers a phone: %s", dev_name, has_owner() ? "yes" : "no");
    return 0;
}

bool molo_link_secure(struct bt_conn *conn)
{
    return conn && bt_conn_get_security(conn) >= BT_SECURITY_L2;
}
