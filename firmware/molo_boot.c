/*
 * Molo boot guard: the very first code the firmware runs.
 *
 * 1. Clean start after Bluetooth OTA updates (soft-reset via GPREGRET2).
 * 2. Rescue path back into Bluetooth DFU mode after repeated early crashes.
 */
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/linker/section_tags.h>
#include <nrf.h>
#include "molo.h"

void SystemInit(void);

#define MB_MAGIC 0x4D4C3031u /* "ML01" */
#define MB_CLEAN_MARK 0xC1
#define MB_DFU_MAGIC_OTA_RESET 0xA8
#define MB_MAX_QUICK_BOOTS 6
#define MB_HEALTHY_AFTER_S 60

enum {
    S_RESETREAS,
    S_GPREGRET,
    S_LFCLKSTAT,
    S_LFCLKSRCCOPY,
    S_HFCLKSTAT,
    S_CLOCK_INTEN,
    S_CLOCK_EVENTS,
    S_POWER_INTEN,
    S_NVIC_ISER0,
    S_NVIC_ISER1,
    S_NVIC_ISPR0,
    S_NVIC_ISPR1,
    S_SCB_ICSR,
    S_SCB_VTOR,
    S_CPU,
    S_RTC0_INTEN,
    S_RTC0_EVTEN,
    S_RTC1_INTEN,
    S_RTC1_EVTEN,
    S_PPI_CHEN,
    S_RADIO_INTEN,
    S_RADIO_STATE,
    S_TIMER0_INTEN,
    S_WDT_RUN,
    S_MWU_REGIONEN,
    S_MWU_INTEN,
    S_TEMP_INTEN,
    S_RNG_INTEN,
    S_ECB_CCM_AAR,
    S_EGU_INTEN,
    S_USB,
    S_SYSTICK,
    S_COUNT
};

struct molo_boot_state {
    uint32_t magic;
    uint32_t quick_boots;
    uint32_t rescues;
    uint32_t passes;
    uint32_t snap[S_COUNT];
};

static __noinit struct molo_boot_state mb;

static void snapshot(uint32_t *s)
{
    s[S_RESETREAS] = NRF_POWER->RESETREAS;
    s[S_GPREGRET] = NRF_POWER->GPREGRET;
    s[S_LFCLKSTAT] = NRF_CLOCK->LFCLKSTAT;
    s[S_LFCLKSRCCOPY] = NRF_CLOCK->LFCLKSRCCOPY;
    s[S_HFCLKSTAT] = NRF_CLOCK->HFCLKSTAT;
    s[S_CLOCK_INTEN] = NRF_CLOCK->INTENSET;
    s[S_CLOCK_EVENTS] = (NRF_CLOCK->EVENTS_HFCLKSTARTED ? 1 : 0) | (NRF_CLOCK->EVENTS_LFCLKSTARTED ? 2 : 0) |
                        (NRF_CLOCK->EVENTS_DONE ? 8 : 0) | (NRF_CLOCK->EVENTS_CTTO ? 16 : 0);
    s[S_POWER_INTEN] = NRF_POWER->INTENSET;
    s[S_NVIC_ISER0] = NVIC->ISER[0];
    s[S_NVIC_ISER1] = NVIC->ISER[1];
    s[S_NVIC_ISPR0] = NVIC->ISPR[0];
    s[S_NVIC_ISPR1] = NVIC->ISPR[1];
    s[S_SCB_ICSR] = SCB->ICSR;
    s[S_SCB_VTOR] = SCB->VTOR;
    s[S_CPU] = (__get_CONTROL() & 0xFF) | ((__get_PRIMASK() & 0xFF) << 8) | ((__get_BASEPRI() & 0xFF) << 16) |
               ((__get_FAULTMASK() & 0xFF) << 24);
    s[S_RTC0_INTEN] = NRF_RTC0->INTENSET;
    s[S_RTC0_EVTEN] = NRF_RTC0->EVTEN;
    s[S_RTC1_INTEN] = NRF_RTC1->INTENSET;
    s[S_RTC1_EVTEN] = NRF_RTC1->EVTEN;
    s[S_PPI_CHEN] = NRF_PPI->CHEN;
    s[S_RADIO_INTEN] = NRF_RADIO->INTENSET;
    s[S_RADIO_STATE] = NRF_RADIO->STATE | (NRF_RADIO->POWER << 8);
    s[S_TIMER0_INTEN] = NRF_TIMER0->INTENSET;
    s[S_WDT_RUN] = NRF_WDT->RUNSTATUS;
    s[S_MWU_REGIONEN] = NRF_MWU->REGIONEN;
    s[S_MWU_INTEN] = NRF_MWU->INTEN | NRF_MWU->NMIEN;
    s[S_TEMP_INTEN] = NRF_TEMP->INTENSET;
    s[S_RNG_INTEN] = NRF_RNG->INTENSET;
    s[S_ECB_CCM_AAR] = (NRF_ECB->INTENSET & 0xFF) | ((NRF_CCM->INTENSET & 0xFF) << 8) | ((NRF_AAR->INTENSET & 0xFF) << 16);
    s[S_EGU_INTEN] = NRF_EGU0->INTENSET | NRF_EGU1->INTENSET | NRF_EGU2->INTENSET | NRF_EGU3->INTENSET |
                     NRF_EGU4->INTENSET | NRF_EGU5->INTENSET;
    s[S_USB] = (NRF_USBD->ENABLE & 0xFF) | ((NRF_POWER->USBREGSTATUS & 0xFF) << 8);
    s[S_SYSTICK] = SysTick->CTRL;
}

void z_arm_platform_init(void)
{
    if (mb.magic != MB_MAGIC) {
        memset(&mb, 0, sizeof(mb));
        mb.magic = MB_MAGIC;
    }

    if ((NRF_POWER->GPREGRET2 & 0xFF) != MB_CLEAN_MARK) {
        snapshot(mb.snap);
        mb.passes++;
        NRF_POWER->RESETREAS = mb.snap[S_RESETREAS];
        NRF_POWER->GPREGRET = 0;
        NRF_POWER->GPREGRET2 = MB_CLEAN_MARK;
        NVIC_SystemReset();
    }
    NRF_POWER->GPREGRET2 = 0;

    if (++mb.quick_boots > MB_MAX_QUICK_BOOTS) {
        mb.quick_boots = 0;
        mb.rescues++;
        NRF_POWER->GPREGRET = MB_DFU_MAGIC_OTA_RESET;
        NVIC_SystemReset();
    }

    SystemInit();
}

static void healthy(struct k_work *w)
{
    mb.quick_boots = 0;
}
static K_WORK_DELAYABLE_DEFINE(healthy_work, healthy);

static int boot_guard_init(void)
{
    k_work_schedule(&healthy_work, K_SECONDS(MB_HEALTHY_AFTER_S));
    return 0;
}
SYS_INIT(boot_guard_init, APPLICATION, 98);

void molo_boot_report(void)
{
    printk("[molo] fw %s, boot: passes=%u quick=%u rescues=%u, found at first entry:", CONFIG_BT_DIS_FW_REV_STR,
           (unsigned) mb.passes, (unsigned) mb.quick_boots, (unsigned) mb.rescues);
    for (int i = 0; i < S_COUNT; i++) {
        printk(" %x", (unsigned) mb.snap[i]);
    }
    printk("\n");
}
