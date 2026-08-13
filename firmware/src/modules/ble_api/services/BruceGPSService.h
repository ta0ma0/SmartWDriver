#pragma once
#if !defined(LITE_VERSION)
#include "BruceBLEService.hpp"
#include <NimBLEServer.h>

class BruceGPSService : public BruceBLEService {
    NimBLECharacteristic *rx_char = nullptr;
    NimBLECharacteristic *tx_char = nullptr;

public:
    BruceGPSService();
    ~BruceGPSService() override;
    void setup(NimBLEServer *pServer) override;
    void end() override;
    size_t send(const uint8_t *data, size_t len);
};
#endif
