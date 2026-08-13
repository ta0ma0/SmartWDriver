#include "core/wifi/wifi_common.h"
#include "core/display.h"
#include "core/mykeyboard.h"
#include "core/powerSave.h"
#include "core/radio_mem.h"
#include "core/ram_profile.h"
#include "core/settings.h"
#include "core/utils.h"
#include "core/wifi/wifi_mac.h"
#include "esp_wifi.h"
#include "modules/ble/ble_common.h"
#include <esp_event.h>
#include <esp_netif.h>
#include <globals.h>

static TaskHandle_t timezoneTaskHandle = NULL;
static bool wifiTransitioning = false;

esp_err_t wifiRawTx(wifi_interface_t ifx, const void *frame, int len, uint8_t retries) {
    esp_err_t err = esp_wifi_80211_tx(ifx, frame, len, false);
    for (uint8_t i = 0; err == ESP_ERR_NO_MEM && i < retries; i++) {
        vTaskDelay(1); // let the driver drain TX buffers and retry
        err = esp_wifi_80211_tx(ifx, frame, len, false);
    }
    return err;
}

void ensureWifiPlatform() {
    // Intentionally a no-op. Arduino's wifiLowLevelInit() (called from
    // WiFi.mode()) owns esp_netif_init() + esp_event_loop_create_default() and
    // creates the default wifi netifs. Calling esp_netif_init() here *before*
    // WiFi.mode() made Network.begin() re-run it -> it must be called exactly
    // once -> silent init failure -> WiFi.mode() returned false.
}

bool prepareWifiRadio() {
    Serial.println("[WIFI] >>> prepareWifiRadio() START");
    Serial.printf("[WIFI] psramFound() = %d\n", psramFound());

    // WiFi.mode()/softAP() default to NVS (FLASH) storage. The tiny 24KB NVS
    // partition fills up over hours of uptime (the persistent-clock task writes
    // every 5 min), which makes esp_wifi_set_mode fail with
    // ESP_ERR_NVS_NOT_ENOUGH_SPACE (0x1105) even though the mode is applied in
    // RAM. Use RAM storage so WiFi never writes NVS. Must be set before the
    // first esp_wifi_init (Arduino applies it inside wifiLowLevelInit).
    WiFi.persistent(false);

    if (psramFound()) {
        Serial.println("[WIFI] PSRAM found, skipping BLE teardown");
        return true;
    }

    Serial.println("[WIFI] No PSRAM - need to handle BLE/WiFi coexistence");
    
#if !defined(LITE_VERSION)
    Serial.printf("[WIFI] isBLEAPIEnabled() = %d\n", isBLEAPIEnabled());
    if (isBLEAPIEnabled()) {
        Serial.println("[WIFI] BLE API is active, WiFi requires it to be disabled");
        Serial.println("[WIFI] Calling displayMessage() for BLE disable confirmation...");
        int8_t choice = displayMessage(
            "WiFi requires BLE off.\nDisable BLE API and start WiFi?",
            "Cancel", nullptr, "Disable BLE", TFT_RED
        );
        Serial.printf("[WIFI] displayMessage returned: %d\n", choice);
        if (choice != 2) {  // User cancelled (0 = Cancel, 2 = Disable BLE)
            Serial.println("[WIFI] User cancelled BLE disable");
            displayInfo("WiFi start cancelled");
            return false;
        }
        Serial.println("[WIFI] stopping BLE API to free RAM");
        displayWarning("Disabling BLE API...", true);
        setBLEAPI(false);
        vTaskDelay(pdMS_TO_TICKS(250));
        Serial.println("[WIFI] setBLEAPI(false) completed");
    } else {
        Serial.println("[WIFI] BLE API not enabled, skipping setBLEAPI(false)");
    }
#endif

    Serial.println("[WIFI] Calling stopBLEStack()...");
    stopBLEStack();
    Serial.println("[WIFI] stopBLEStack() completed");
    vTaskDelay(pdMS_TO_TICKS(100));
    Serial.println("[WIFI] Delay after stopBLEStack completed");

    // Force clean radio reset through Arduino WiFi layer
    // This ensures esp_wifi_deinit/init are called via Arduino's internal tracking
    Serial.println("[WIFI] Forcing WiFi radio reset via WiFi.mode(WIFI_OFF)...");
    if (!WiFi.mode(WIFI_OFF)) {
        Serial.println("[WIFI] WARNING: WiFi.mode(WIFI_OFF) failed, continuing anyway");
    } else {
        Serial.println("[WIFI] WiFi.mode(WIFI_OFF) succeeded");
    }
    vTaskDelay(pdMS_TO_TICKS(100));

    // On no-PSRAM boards, ensure we have enough DMA memory for WiFi
    if (!radioHasMemForWifi()) {
        Serial.println("[WIFI] ERROR: Not enough DMA memory for WiFi");
        displayError("Low RAM: free BLE/SD first", true);
        return false;
    }
    Serial.printf("[WIFI] DMA memory OK: %zu bytes\n", radioLargestDmaBlock());

    // Do NOT call esp_wifi_deinit/init manually - let Arduino WiFi handle init
    // via its own lowLevelInitDone tracking in WiFi.mode()

    Serial.println("[WIFI] >>> prepareWifiRadio() END - SUCCESS");
    return true;
}

bool _wifiConnect(const String &ssid, int encryption) {
    String password = bruceConfig.getWifiPassword(ssid);
    if (password == "" && encryption > 0) { password = keyboard(password, 63, "Network Password:", true); }
    if (password == "\x1B") return false;
    bool connected = _connectToWifiNetwork(ssid, password);
    bool retry = false;

    while (!connected) {
        wakeUpScreen();

        options = {
            {"Retry",  [&]() { retry = true; } },
            {"Cancel", [&]() { retry = false; }},
        };
        loopOptions(options);

        if (!retry) {
            wifiDisconnect();
            return false;
        }

        password = keyboard(password, 63, "Network Password:", true);
        if (password == "\x1B") {
            wifiDisconnect();
            return false;
        }
        connected = _connectToWifiNetwork(ssid, password);
    }

    if (connected) {
        wifiConnected = true;
        wifiIP = WiFi.localIP().toString();
        bruceConfig.addWifiCredential(ssid, password);

        // Start timezone update in background if not already running
        if (timezoneTaskHandle == NULL) {
            xTaskCreate(updateTimezoneTask, "updateTimezone", 4096, NULL, 1, &timezoneTaskHandle);
        }
    }

    delay(200);
    return connected;
}

bool _connectToWifiNetwork(const String &ssid, const String &pwd) {
    if (FORCE_RADIO_TEARDOWN_ON_SWITCH) {
        if (BLEConnected) {
            displayWarning("Board with no PSRAM, closing BLE Stack");
            vTaskDelay(700 / portTICK_PERIOD_MS);
        }
        stopBLEStack();
        vTaskDelay(300 / portTICK_PERIOD_MS);
    }

    RAM_LOG("wifi pre-mode"); // Wi-Fi is already up from the menu scan by this point
    drawMainBorderWithTitle("WiFi Connect");
    padprintln("");
    padprint("Connecting to: " + ssid + ".");
    WiFi.mode(WIFI_MODE_STA);
    RAM_LOG("wifi post-mode");
    vTaskDelay(10 / portTICK_PERIOD_MS);
    WiFi.begin(ssid, pwd);

    int i = 1;
    while (WiFi.status() != WL_CONNECTED) {
        if (tft.getCursorX() >= tftWidth - 12) {
            padprintln("");
            padprint("");
        }
#ifdef HAS_SCREEN
        tft.print(".");
#else
        Serial.print(".");
#endif

        if (i > 20) {
            displayError("Wifi Offline");
            vTaskDelay(500 / portTICK_RATE_MS);
            break;
        }

        vTaskDelay(500 / portTICK_RATE_MS);
        i++;
    }

    return WiFi.status() == WL_CONNECTED;
}

bool _setupAP() {
    Serial.println("[WIFI] >>> _setupAP() START");
    const IPAddress AP_GATEWAY(192, 168, 4, 1);
    const String expectedSsid = bruceConfig.wifiAp.ssid;

    if (expectedSsid.isEmpty() || bruceConfig.wifiAp.pwd.length() < 8) {
        Serial.println("[WIFI] invalid AP credentials");
        displayError("Invalid AP credentials", true);
        return false;
    }

    Serial.printf("[WIFI] Calling WiFi.softAP() with SSID=%s, pwd=%s\n", expectedSsid.c_str(), bruceConfig.wifiAp.pwd.c_str());
    if (!WiFi.softAP(bruceConfig.wifiAp.ssid, bruceConfig.wifiAp.pwd, 6, 0, 4, false)) {
        Serial.println("[WIFI] softAP failed");
        displayError("AP start failed", true);
        return false;
    }
    Serial.println("[WIFI] WiFi.softAP() succeeded");
    {
        // Probe: was the AP actually started by softAP()? If it was, esp_wifi_start()
        // returns ESP_ERR_WIFI_STATE (already started). If it returns ESP_OK here the
        // original "success" was cosmetic and this call starts the radio for real.
        esp_err_t startProbe = esp_wifi_start();
        wifi_config_t apConf;
        esp_err_t cfgErr = esp_wifi_get_config(WIFI_IF_AP, &apConf);
        Serial.printf("[WIFI] probe esp_wifi_start()=0x%x (%s); mode=%d stations=%u ssid=%s cfg_err=0x%x (%s)\n",
                      startProbe, esp_err_to_name(startProbe),
                      WiFi.getMode(), WiFi.softAPgetStationNum(), WiFi.softAPSSID().c_str(),
                      cfgErr, esp_err_to_name(cfgErr));
    }

    // Apply the IP configuration after the AP exists. Some ESP32/IDF
    // combinations reject changing DHCP state before the AP is started.
    if (!WiFi.softAPConfig(AP_GATEWAY, AP_GATEWAY, IPAddress(255, 255, 255, 0))) {
        Serial.println("[WIFI] softAPConfig failed; keeping default AP IP");
    } else {
        Serial.println("[WIFI] softAPConfig succeeded");
    }

    if (WiFi.softAPSSID() != expectedSsid) {
        Serial.println("[WIFI] AP SSID mismatch: " + WiFi.softAPSSID());
        WiFi.softAPdisconnect(true);
        vTaskDelay(pdMS_TO_TICKS(100));
        if (!WiFi.mode(WIFI_AP) || !WiFi.softAP(expectedSsid, bruceConfig.wifiAp.pwd, 6, 0, 4, false) ||
            WiFi.softAPSSID() != expectedSsid) {
            Serial.println("[WIFI] failed to apply AP credentials");
            displayError("AP credentials failed", true);
            return false;
        }
    }

    wifiIP = WiFi.softAPIP().toString(); // update global var
    Serial.println("IP: " + wifiIP);
    Serial.println("SSID: " + WiFi.softAPSSID());
    wifiConnected = true;
    Serial.println("[WIFI] >>> _setupAP() END - SUCCESS");
    return true;
}

void wifiDisconnect() {
    wifiTransitioning = true;

    WiFi.softAPdisconnect(true); // turn off AP mode
    vTaskDelay(10 / portTICK_PERIOD_MS);
    WiFi.disconnect(true, true); // turn off STA mode
    vTaskDelay(10 / portTICK_PERIOD_MS);
    WiFi.mode(WIFI_OFF); // enforces WIFI_OFF mode
    vTaskDelay(10 / portTICK_PERIOD_MS);

    wifiConnected = false;
    wifiTransitioning = false;
}

bool wifiConnectMenu(wifi_mode_t mode) {
    Serial.printf("[WIFI] >>> wifiConnectMenu(mode=%d) START\n", mode);
    Serial.printf("[WIFI] WiFi.isConnected() = %d\n", WiFi.isConnected());
    Serial.printf("[WIFI] WiFi.getMode() = %d\n", WiFi.getMode());
    Serial.printf("[WIFI] FORCE_RADIO_TEARDOWN_ON_SWITCH = %d\n", FORCE_RADIO_TEARDOWN_ON_SWITCH);
    
    if (WiFi.isConnected()) {
        Serial.println("[WIFI] Already connected, returning false");
        return false;
    }

    if (FORCE_RADIO_TEARDOWN_ON_SWITCH) {
        Serial.println("[WIFI] FORCE_RADIO_TEARDOWN_ON_SWITCH enabled, stopping BLE stack");
        stopBLEStack();
        vTaskDelay(100 / portTICK_PERIOD_MS);
    }

    // Check if WiFi is in transition
    if (wifiTransitioning) {
        displayTextLine("WiFi busy, please wait...");
        vTaskDelay(500 / portTICK_PERIOD_MS);
        return false;
    }

    Serial.println("[WIFI] Calling prepareWifiRadio()...");
    if (!prepareWifiRadio()) {
        Serial.println("[WIFI] prepareWifiRadio() returned false (user cancelled)");
        return false;
    }
    Serial.println("[WIFI] prepareWifiRadio() returned true");

    Serial.println("[WIFI] Calling ensureWifiPlatform()...");
    ensureWifiPlatform();
    Serial.println("[WIFI] ensureWifiPlatform() completed");

    Serial.printf("[WIFI] Switching to mode: %d\n", mode);
    switch (mode) {
        case WIFI_AP: // access point
            // Reset any stale AP/STA state before creating the configured AP.
            if (WiFi.getMode() != WIFI_MODE_NULL) {
                WiFi.softAPdisconnect(true);
                WiFi.disconnect(true, true);
                if (!WiFi.mode(WIFI_OFF)) {
                    esp_err_t err = esp_wifi_set_mode(WIFI_MODE_NULL);
                    Serial.printf("[WIFI] failed to reset WiFi before AP start: 0x%x (%s)\n", err, esp_err_to_name(err));
                    displayError("WiFi reset failed", true);
                    return false;
                }
                vTaskDelay(pdMS_TO_TICKS(100));
            }
            Serial.printf("[WIFI] pre-AP heap: free=%d dma_largest=%zu\n", ESP.getFreeHeap(), radioLargestDmaBlock());
            if (!WiFi.mode(WIFI_AP)) {
                esp_err_t err = esp_wifi_set_mode(WIFI_MODE_AP);
                wifi_mode_t curMode = WIFI_MODE_NULL;
                esp_err_t getErr = esp_wifi_get_mode(&curMode);
                Serial.printf("[WIFI] WiFi.mode(WIFI_AP)=false; real esp_wifi_set_mode(AP)=0x%x (%s); getMode()=0x%x (err=0x%x); post heap free=%d dma_largest=%zu\n",
                              err, esp_err_to_name(err), curMode, getErr, ESP.getFreeHeap(), radioLargestDmaBlock());
                displayError("Failed starting WIFI", true);
                return false;
            }
            return _setupAP();

        case WIFI_STA: { // station mode
            int nets;
            if (!radioHasMemForWifi()) {
                displayError("Low RAM: free BLE/SD first", true);
                return false;
            }
            if (!WiFi.mode(WIFI_MODE_STA)) {
                esp_err_t err = esp_wifi_set_mode(WIFI_MODE_STA);
                wifi_mode_t curMode = WIFI_MODE_NULL;
                esp_err_t getErr = esp_wifi_get_mode(&curMode);
                Serial.printf("[WIFI] WiFi.mode(WIFI_STA)=false; real esp_wifi_set_mode(STA)=0x%x (%s); getMode()=0x%x (err=0x%x); heap free=%d\n",
                              err, esp_err_to_name(err), curMode, getErr, ESP.getFreeHeap());
                displayError("Failed starting WIFI", true);
                return false;
            }

            // wifiMACMenu();
            applyConfiguredMAC();

            bool refresh_scan = false;
            do {
                displayTextLine("Scanning..");
                nets = WiFi.scanNetworks();

                String selSsid = "";
                int selEnc = 0;
                bool selHidden = false;

                options = {};
                for (int i = 0; i < nets; i++) {
                    if (options.size() < 250) {
                        String ssid = WiFi.SSID(i);
                        int encryptionType = WiFi.encryptionType(i);
                        int32_t rssi = WiFi.RSSI(i);
                        int32_t ch = WiFi.channel(i);
                        // Check if the network is secured
                        String encryptionPrefix = (encryptionType == WIFI_AUTH_OPEN) ? "" : "#";
                        String encryptionTypeStr;
                        switch (encryptionType) {
                            case WIFI_AUTH_OPEN: encryptionTypeStr = "Open"; break;
                            case WIFI_AUTH_WEP: encryptionTypeStr = "WEP"; break;
                            case WIFI_AUTH_WPA_PSK: encryptionTypeStr = "WPA/PSK"; break;
                            case WIFI_AUTH_WPA2_PSK: encryptionTypeStr = "WPA2/PSK"; break;
                            case WIFI_AUTH_WPA_WPA2_PSK: encryptionTypeStr = "WPA/WPA2/PSK"; break;
                            case WIFI_AUTH_WPA2_ENTERPRISE: encryptionTypeStr = "WPA2/Enterprise"; break;
                            default: encryptionTypeStr = "Unknown"; break;
                        }

                        String optionText = encryptionPrefix + ssid + "(" + String(rssi) + "|" +
                                            encryptionTypeStr + "|ch." + String(ch) + ")";

                        options.push_back({optionText.c_str(), [&selSsid, &selEnc, ssid, encryptionType]() {
                                               selSsid = ssid;
                                               selEnc = encryptionType;
                                           }});
                    }
                }
                WiFi.scanDelete();
                options.push_back({"Hidden SSID", [&selHidden]() { selHidden = true; }});
                addOptionToMainMenu();

                loopOptions(options);
                options.clear();

                if (returnToMenu) {
                    refresh_scan = false;
                } else if (selHidden) {
                    String __ssid = keyboard("", 32, "Your SSID");
                    if (__ssid != "\x1B") _wifiConnect(__ssid.c_str(), 8);
                    refresh_scan = false;
                } else if (selSsid != "") {
                    _wifiConnect(selSsid, selEnc);
                    refresh_scan = false;
                } else if (check(EscPress)) {
                    refresh_scan = true;
                } else {
                    refresh_scan = false;
                }
            } while (refresh_scan);
        } break;

        case WIFI_AP_STA: // repeater mode
                          // _setupRepeater();
            break;

        default: // error handling
            Serial.println("Unknown wifi mode: " + String(mode));
            break;
    }

    if (returnToMenu) {
        wifiDisconnect(); // Forced turning off the wifi module if exiting back to the menu
        return false;
    }
    return wifiConnected;
}

void wifiConnectTask(void *pvParameters) {
    if (WiFi.status() == WL_CONNECTED) return;

    if (FORCE_RADIO_TEARDOWN_ON_SWITCH) {
        stopBLEStack();
        vTaskDelay(100 / portTICK_PERIOD_MS);
    }

    // Check if WiFi is in transition
    if (wifiTransitioning) {
        vTaskDelete(NULL);
        return;
    }

    // No-PSRAM guard: don't bring Wi-Fi up if the contiguous DMA block is too
    // small (e.g. BLE already active) — the scan would half-init the driver and
    // crash on teardown. Silent bail: this is a background auto-connect task.
    if (!radioHasMemForWifi()) {
        vTaskDelete(NULL);
        return;
    }

    WiFi.mode(WIFI_MODE_STA);
    int nets = WiFi.scanNetworks();
    String ssid;
    String pwd;

    for (int i = 0; i < nets; i++) {
        ssid = WiFi.SSID(i);
        pwd = bruceConfig.getWifiPassword(ssid);
        if (pwd == "") continue;

        WiFi.begin(ssid, pwd);
        for (int i = 0; i < 50; i++) {
            if (WiFi.status() == WL_CONNECTED) {
                wifiConnected = true;
                wifiIP = WiFi.localIP().toString();

                // Start timezone update in background if not already running
                if (timezoneTaskHandle == NULL) {
                    xTaskCreate(updateTimezoneTask, "updateTimezone", 4096, NULL, 1, &timezoneTaskHandle);
                }
                drawStatusBar();
                break;
            }
            vTaskDelay(100 / portTICK_RATE_MS);
        }
    }
    WiFi.scanDelete();

    vTaskDelete(NULL);
    return;
}

String checkMAC() { return String(WiFi.macAddress()); }

bool wifiConnecttoKnownNet(void) {
    if (WiFi.isConnected()) return true; // safeguard

    if (FORCE_RADIO_TEARDOWN_ON_SWITCH) {
        stopBLEStack();
        vTaskDelay(100 / portTICK_PERIOD_MS);
    }

    // Check if WiFi is in transition
    if (wifiTransitioning) {
        displayTextLine("WiFi busy, please wait...");
        vTaskDelay(500 / portTICK_PERIOD_MS);
        return false;
    }

    // No-PSRAM guard: refuse before the scan brings Wi-Fi up in low memory.
    if (!radioHasMemForWifi()) {
        displayError("Low RAM: free BLE/SD first", true);
        return false;
    }

    bool result = false;
    int nets;
    // WiFi.mode(WIFI_MODE_STA);
    displayTextLine("Scanning Networks..");
    WiFi.disconnect(true, true);
    vTaskDelay(10 / portTICK_PERIOD_MS);
    nets = WiFi.scanNetworks();
    for (int i = 0; i < nets; i++) {
        vTaskDelay(10 / portTICK_PERIOD_MS);
        String ssid = WiFi.SSID(i);
        String password = bruceConfig.getWifiPassword(ssid);
        if (password != "") {
            Serial.println("Connecting to: " + ssid);
            result = _connectToWifiNetwork(ssid, password);
        }
        // Maybe it finds a known network and can't connect, then try the next
        // until it gets connected (or not)
        if (result) {
            Serial.println("Connected to: " + ssid);
            break;
        }
    }
    if (WiFi.status() == WL_CONNECTED) {
        wifiConnected = true;
        wifiIP = WiFi.localIP().toString();

        // Start timezone update in background if not already running
        if (timezoneTaskHandle == NULL) {
            xTaskCreate(updateTimezoneTask, "updateTimezone", 4096, NULL, 1, &timezoneTaskHandle);
        }
    }
    return result;
}

void updateTimezoneTask(void *pvParameters) {
    // Wait a bit for connection to stabilize before updating timezone
    vTaskDelay(5000 / portTICK_PERIOD_MS);

    // Only update timezone if WiFi is still connected
    if (WiFi.isConnected() && wifiConnected) { updateClockTimezone(); }

    // Clear the task handle before deleting
    timezoneTaskHandle = NULL;
    vTaskDelete(NULL);
}
