package dev.stend003.smartwdriver.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.stend003.smartwdriver.core.AppState

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(
    status: AppState.BridgeStatus,
    running: Boolean,
    onToggle: () -> Unit,
    onDeviceSelected: (String) -> Unit
) {
    val statusMessage by AppState.statusMessage.collectAsState()
    val connectedDevice by AppState.connectedDevice.collectAsState()
    val satellites by AppState.satellites.collectAsState()
    val usedInFix by AppState.usedInFix.collectAsState()
    val hasFix by AppState.hasFix.collectAsState()
    val synthetic by AppState.synthetic.collectAsState()
    val bytesSent by AppState.bytesSent.collectAsState()

    var showPicker by remember { mutableStateOf(false) }
    var showSettings by remember { mutableStateOf(false) }

    Scaffold(
        topBar = {
            TopAppBar(title = { Text("SmartWDriver") })
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .padding(padding)
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        text = statusLabel(status, running),
                        style = MaterialTheme.typography.headlineSmall,
                        color = statusColor(status)
                    )
                    if (statusMessage.isNotBlank()) {
                        Spacer(Modifier.height(4.dp))
                        Text(statusMessage, style = MaterialTheme.typography.bodyMedium)
                    }
                    if (connectedDevice != null) {
                        Spacer(Modifier.height(4.dp))
                        Text(
                            "Device: $connectedDevice",
                            style = MaterialTheme.typography.bodySmall
                        )
                    }
                }
            }

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(
                    onClick = { showPicker = true },
                    modifier = Modifier.weight(1f)
                ) { Text("Device…") }
                OutlinedButton(
                    onClick = { showSettings = true },
                    modifier = Modifier.weight(1f)
                ) { Text("Settings") }
            }

            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("GNSS", style = MaterialTheme.typography.titleMedium)
                    Spacer(Modifier.height(8.dp))
                    StatRow("Satellites", "$usedInFix/$satellites")
                    StatRow("Fix", if (hasFix) "YES" else "no")
                    StatRow("Source", if (synthetic) "synthetic" else "real NMEA")
                    StatRow("Bytes sent", bytesSent.toString())
                }
            }

            Button(
                onClick = onToggle,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(64.dp)
            ) {
                Text(if (running) "Stop bridge" else "Start bridge")
            }

            FixCard()
        }
    }

    if (showPicker) {
        DevicePickerSheet(
            onDismiss = { showPicker = false },
            onDeviceSelected = onDeviceSelected
        )
    }
    if (showSettings) {
        SettingsSheet(onDismiss = { showSettings = false })
    }
}

private fun statusLabel(status: AppState.BridgeStatus, running: Boolean): String = when (status) {
    AppState.BridgeStatus.IDLE -> if (running) "Starting…" else "Off"
    AppState.BridgeStatus.SCANNING -> "Scanning"
    AppState.BridgeStatus.CONNECTING -> "Connecting"
    AppState.BridgeStatus.CONNECTED -> "Running"
    AppState.BridgeStatus.ERROR -> "Error"
}

@Composable
private fun statusColor(status: AppState.BridgeStatus) = when (status) {
    AppState.BridgeStatus.CONNECTED -> MaterialTheme.colorScheme.primary
    AppState.BridgeStatus.ERROR -> MaterialTheme.colorScheme.error
    else -> MaterialTheme.colorScheme.onSurface
}

@Composable
private fun StatRow(label: String, value: String) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 2.dp),
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        Text(label, style = MaterialTheme.typography.bodyMedium)
        Text(value, style = MaterialTheme.typography.bodyMedium)
    }
}
