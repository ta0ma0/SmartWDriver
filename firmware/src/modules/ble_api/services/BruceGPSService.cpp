#if !defined(LITE_VERSION)
#include "BruceGPSService.h"
#include "modules/ble/ble_common.h" // bleNotifyRetry
#include "modules/gps/gps_feed.h"
#include <NimBLEDevice.h>

static const NimBLEUUID GPS_SERVICE_UUID("6e400001-b5a3-f393-e0a9-e50e24dcca9e");
static const NimBLEUUID GPS_RX_UUID("6e400002-b5a3-f393-e0a9-e50e24dcca9e");
static const NimBLEUUID GPS_TX_UUID("6e400003-b5a3-f393-e0a9-e50e24dcca9e");

class BruceGPSCallbacks : public NimBLECharacteristicCallbacks {
    void onWrite(NimBLECharacteristic *pCharacteristic, NimBLEConnInfo &connInfo) override {
        std::string value = pCharacteristic->getValue();
        if (!value.empty()) {
            Serial.printf("[GPSBLE] onWrite %u bytes, fifo_avail=%d\n", (unsigned)value.size(), GpsBleFifo::available());
            GpsBleFifo::write(reinterpret_cast<const uint8_t *>(value.data()), value.size());
        }
    }
};

BruceGPSService::BruceGPSService() : BruceBLEService() {}

BruceGPSService::~BruceGPSService() {}

void BruceGPSService::setup(NimBLEServer *pServer) {
    pService = pServer->createService(GPS_SERVICE_UUID);

    rx_char = pService->createCharacteristic(
        GPS_RX_UUID, NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR
    );
    tx_char = pService->createCharacteristic(GPS_TX_UUID, NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::NOTIFY);

    rx_char->setCallbacks(new BruceGPSCallbacks());

    pService->start();
    pServer->getAdvertising()->addServiceUUID(pService->getUUID());
}

void BruceGPSService::end() {}

size_t BruceGPSService::send(const uint8_t *data, size_t len) {
    if (tx_char == nullptr || len == 0) return 0;
    bleNotifyRetry(tx_char, data, len);
    vTaskDelay(pdMS_TO_TICKS(10));
    return len;
}

#endif
