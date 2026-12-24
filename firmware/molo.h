#ifndef MOLO_H
#define MOLO_H

#include <stdbool.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/uuid.h>

/* Molo control service 4D6F6C6F-0000-4000-8000-000000000000 ("Molo") */
#define MOLO_SERVICE_UUID BT_UUID_128_ENCODE(0x4D6F6C6F, 0x0000, 0x4000, 0x8000, 0x000000000000ULL)
#define MOLO_CONTROL_UUID BT_UUID_128_ENCODE(0x4D6F6C6F, 0x0001, 0x4000, 0x8000, 0x000000000000ULL)

#define MOLO_CMD_UNBIND 0x01

int molo_after_bt_enable(void);       /* load bonds, set Molo-XXXX name, register pairing policy */
int molo_adv_start(void);             /* start advertising with Molo name + manufacturer data */
bool molo_link_secure(struct bt_conn *conn);
void molo_boot_report(void);          /* molo_boot.c: one status line on the USB serial console */

#endif
