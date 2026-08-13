#include "gps_feed.h"
#include <globals.h>

#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

static constexpr size_t GPS_BLE_FIFO_CAP = 4096;
static uint8_t gpsBleFifoBuf[GPS_BLE_FIFO_CAP];
static volatile size_t gpsBleFifoHead = 0;
static volatile size_t gpsBleFifoTail = 0;
static volatile size_t gpsBleFifoCount = 0;
static SemaphoreHandle_t gpsBleFifoMutex = nullptr;

static void gpsBleFifoLock() {
    if (gpsBleFifoMutex == nullptr) gpsBleFifoMutex = xSemaphoreCreateMutex();
    if (gpsBleFifoMutex != nullptr) xSemaphoreTake(gpsBleFifoMutex, portMAX_DELAY);
}

static void gpsBleFifoUnlock() {
    if (gpsBleFifoMutex != nullptr) xSemaphoreGive(gpsBleFifoMutex);
}

void GpsBleFifo::write(const uint8_t *data, size_t len) {
    gpsBleFifoLock();
    for (size_t i = 0; i < len && gpsBleFifoCount < GPS_BLE_FIFO_CAP; i++) {
        gpsBleFifoBuf[gpsBleFifoTail] = data[i];
        gpsBleFifoTail = (gpsBleFifoTail + 1) % GPS_BLE_FIFO_CAP;
        gpsBleFifoCount++;
    }
    gpsBleFifoUnlock();
}

int GpsBleFifo::available() { return (int)gpsBleFifoCount; }

int GpsBleFifo::read() {
    gpsBleFifoLock();
    if (gpsBleFifoCount == 0) {
        gpsBleFifoUnlock();
        return -1;
    }
    uint8_t b = gpsBleFifoBuf[gpsBleFifoHead];
    gpsBleFifoHead = (gpsBleFifoHead + 1) % GPS_BLE_FIFO_CAP;
    gpsBleFifoCount--;
    gpsBleFifoUnlock();
    return (int)b;
}

void GpsBleFifo::reset() {
    gpsBleFifoLock();
    gpsBleFifoHead = 0;
    gpsBleFifoTail = 0;
    gpsBleFifoCount = 0;
    gpsBleFifoUnlock();
}

IGpsFeed *createGpsFeed(HardwareSerial *uart, bool useBle) {
    if (useBle) return new BleGpsFeed();
    UartGpsFeed *feed = new UartGpsFeed(uart);
    feed->configure(bruceConfigPins.gpsBaudrate, bruceConfigPins.gps_bus.rx, bruceConfigPins.gps_bus.tx);
    return feed;
}
