/*
 * Molo Pendant main loop — C+ Stealth Breathing LED policy:
 *  - Boot confirmation: blue LED 300 ms -> off 150 ms
 *  - Connected & encrypted: blue LED 300 ms -> full stealth (all LEDs off)
 *  - Disconnected / searching: brief red pulse 80 ms every 2 s
 */
#include <zephyr/bluetooth/conn.h>
#include <zephyr/kernel.h>
#include "transport.h"
#include "mic.h"
#include "utils.h"
#include "led.h"
#include "config.h"
#include "audio.h"
#include "codec.h"

static void codec_handler(uint8_t *data, size_t len)
{
    broadcast_audio_packets(data, len);
}

static void mic_handler(int16_t *buffer)
{
    codec_receive_pcm(buffer, MIC_BUFFER_SAMPLES);
}

void bt_ctlr_assert_handle(char *name, int type)
{
    if (name != NULL) {
        printk("Bt assert-> %s", name);
    }
}

bool is_connected = false;
bool is_charging = false;

enum led_mode {
    LED_MODE_BOOT = 0,
    LED_MODE_CONNECT_ON,
    LED_MODE_STEALTH,
    LED_MODE_RED_WAIT,
    LED_MODE_RED_ON,
};

static struct k_spinlock led_lock;
static struct bt_conn *active_enc_conn;
static uint32_t enc_gen;
static bool boot_done;
static enum led_mode cur_mode = LED_MODE_BOOT;
static uint32_t seen_gen;
static int64_t blue_off_at;
static struct k_work_delayable led_work;

static void led_all_off(void)
{
    set_led_red(false);
    set_led_green(false);
    set_led_blue(false);
}

static void led_work_handler(struct k_work *work)
{
    ARG_UNUSED(work);
    k_spinlock_key_t key = k_spin_lock(&led_lock);
    bool ready = boot_done;
    bool enc = (active_enc_conn != NULL);
    uint32_t gen = enc_gen;
    k_spin_unlock(&led_lock, key);

    if (!ready) {
        return;
    }

    if (enc) {
        if (gen != seen_gen) {
            /* New encrypted connection: blue LED 300 ms then stealth off */
            seen_gen = gen;
            led_all_off();
            set_led_blue(true);
            cur_mode = LED_MODE_CONNECT_ON;
            blue_off_at = k_uptime_get() + 300;
            k_work_reschedule(&led_work, K_MSEC(300));
        } else if (cur_mode == LED_MODE_CONNECT_ON) {
            int64_t rem = blue_off_at - k_uptime_get();
            if (rem > 0) {
                k_work_reschedule(&led_work, K_MSEC(rem));
            } else {
                led_all_off();
                cur_mode = LED_MODE_STEALTH;
            }
        }
        return;
    }

    if (cur_mode == LED_MODE_BOOT || cur_mode == LED_MODE_CONNECT_ON || cur_mode == LED_MODE_STEALTH) {
        led_all_off();
        cur_mode = LED_MODE_RED_WAIT;
        k_work_reschedule(&led_work, K_MSEC(2000));
    } else if (cur_mode == LED_MODE_RED_ON) {
        set_led_red(false);
        cur_mode = LED_MODE_RED_WAIT;
        k_work_reschedule(&led_work, K_MSEC(1920));
    } else {
        led_all_off();
        set_led_red(true);
        cur_mode = LED_MODE_RED_ON;
        k_work_reschedule(&led_work, K_MSEC(80));
    }
}

static void molo_led_security_changed(struct bt_conn *conn, bt_security_t level, enum bt_security_err err)
{
    if (!err && level >= BT_SECURITY_L2) {
        k_spinlock_key_t key = k_spin_lock(&led_lock);
        bool changed = (active_enc_conn != conn);
        active_enc_conn = conn;
        if (changed) {
            enc_gen++;
        }
        bool ready = boot_done;
        k_spin_unlock(&led_lock, key);
        if (ready && changed) {
            k_work_reschedule(&led_work, K_NO_WAIT);
        }
    }
}

static void molo_led_disconnected(struct bt_conn *conn, uint8_t reason)
{
    ARG_UNUSED(reason);
    k_spinlock_key_t key = k_spin_lock(&led_lock);
    bool was_active = (active_enc_conn == conn);
    if (was_active) {
        active_enc_conn = NULL;
    }
    bool ready = boot_done;
    k_spin_unlock(&led_lock, key);
    if (ready && was_active) {
        k_work_reschedule(&led_work, K_NO_WAIT);
    }
}

BT_CONN_CB_DEFINE(molo_led_conn_cb) = {
    .disconnected = molo_led_disconnected,
    .security_changed = molo_led_security_changed,
};

int main(void)
{
    k_work_init_delayable(&led_work, led_work_handler);
    ASSERT_OK(led_start());
    led_all_off();

    ASSERT_OK(transport_start());

    set_codec_callback(codec_handler);
    ASSERT_OK(codec_start());

    set_mic_callback(mic_handler);
    ASSERT_OK(mic_start());

    /* Boot receipt: blue LED 300 ms -> off 150 ms */
    set_led_blue(true);
    k_msleep(300);
    led_all_off();
    k_msleep(150);

    k_spinlock_key_t key = k_spin_lock(&led_lock);
    boot_done = true;
    k_spin_unlock(&led_lock, key);
    k_work_reschedule(&led_work, K_NO_WAIT);

    while (1) {
        k_sleep(K_FOREVER);
    }

    return 0;
}
