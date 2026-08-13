#ifndef GPS_FEED_H
#define GPS_FEED_H

#include <Arduino.h>
#include <HardwareSerial.h>

enum GpsSource : uint8_t {
    GPS_SOURCE_UART = 0,
    GPS_SOURCE_BLE = 1,
};

class IGpsFeed {
public:
    virtual ~IGpsFeed() = default;
    virtual int available() = 0;
    virtual int read() = 0;
    virtual void begin() {}
    virtual void end() {}
};

class UartGpsFeed : public IGpsFeed {
    HardwareSerial *serial;
    uint32_t baud;
    uint8_t rx;
    uint8_t tx;

public:
    UartGpsFeed(HardwareSerial *s) : serial(s), baud(9600), rx(GPIO_NUM_NC), tx(GPIO_NUM_NC) {}
    void configure(uint32_t b, uint8_t r, uint8_t t) {
        baud = b;
        rx = r;
        tx = t;
    }
    int available() override { return serial->available(); }
    int read() override { return serial->read(); }
    void begin() override { serial->begin(baud, SERIAL_8N1, rx, tx); }
    void end() override { serial->end(); }
};

class GpsBleFifo {
public:
    static void write(const uint8_t *data, size_t len);
    static int available();
    static int read();
    static void reset();
};

class BleGpsFeed : public IGpsFeed {
public:
    int available() override { return GpsBleFifo::available(); }
    int read() override { return GpsBleFifo::read(); }
    void begin() override { GpsBleFifo::reset(); }
};

IGpsFeed *createGpsFeed(HardwareSerial *uart, bool useBle);

#endif // GPS_FEED_H
