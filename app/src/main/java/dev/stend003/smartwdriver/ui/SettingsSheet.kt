package dev.stend003.smartwdriver.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.stend003.smartwdriver.core.GattProfiles
import dev.stend003.smartwdriver.core.Settings

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsSheet(onDismiss: () -> Unit) {
    var preset by remember { mutableStateOf(Settings.preset) }
    var customSvc by remember { mutableStateOf(Settings.customService) }
    var customRx by remember { mutableStateOf(Settings.customRx) }
    var customTx by remember { mutableStateOf(Settings.customTx) }
    var reconnect by remember { mutableStateOf(Settings.reconnect) }
    var keepScreenOn by remember { mutableStateOf(Settings.keepScreenOn) }

    val sheetState = rememberModalBottomSheetState()

    ModalBottomSheet(onDismissRequest = {
        Settings.preset = preset
        Settings.customService = customSvc
        Settings.customRx = customRx
        Settings.customTx = customTx
        Settings.reconnect = reconnect
        Settings.keepScreenOn = keepScreenOn
        dev.stend003.smartwdriver.core.AppState.setKeepScreenOn(keepScreenOn)
        onDismiss()
    }, sheetState = sheetState) {
        Column(modifier = Modifier.padding(bottom = 32.dp)) {
            Text(
                "Settings",
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.padding(horizontal = 16.dp)
            )

            Text(
                "Service profile",
                style = MaterialTheme.typography.titleSmall,
                modifier = Modifier.padding(16.dp)
            )
            ProfileRow("Bruce-GPS NUS", "6e400001… (default)", preset == GattProfiles.PRESET_BRUCE_GPS) {
                preset = GattProfiles.PRESET_BRUCE_GPS
            }
            ProfileRow("Bruce CLI", "4371ec0b…", preset == GattProfiles.PRESET_BRUCE_CLI) {
                preset = GattProfiles.PRESET_BRUCE_CLI
            }
            ProfileRow("Custom", "manual UUIDs", preset == GattProfiles.PRESET_CUSTOM) {
                preset = GattProfiles.PRESET_CUSTOM
            }

            if (preset == GattProfiles.PRESET_CUSTOM) {
                OutlinedTextField(
                    value = customSvc,
                    onValueChange = { customSvc = it },
                    label = { Text("Service UUID") },
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 4.dp)
                )
                OutlinedTextField(
                    value = customRx,
                    onValueChange = { customRx = it },
                    label = { Text("RX UUID (write)") },
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 4.dp)
                )
                OutlinedTextField(
                    value = customTx,
                    onValueChange = { customTx = it },
                    label = { Text("TX UUID (notify, optional)") },
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 4.dp)
                )
            }

            SettingRow("Auto-reconnect", reconnect) { reconnect = it }
            SettingRow("Keep screen on", keepScreenOn) { keepScreenOn = it }
        }
    }
}

@Composable
private fun ProfileRow(label: String, hint: String, selected: Boolean, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 2.dp)
    ) {
        RadioButton(selected = selected, onClick = onClick)
        Column(modifier = Modifier.padding(start = 8.dp, top = 8.dp)) {
            Text(label, style = MaterialTheme.typography.bodyLarge)
            Text(hint, style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun SettingRow(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 8.dp)
    ) {
        Text(
            label,
            style = MaterialTheme.typography.bodyLarge,
            modifier = Modifier.weight(1f)
        )
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
