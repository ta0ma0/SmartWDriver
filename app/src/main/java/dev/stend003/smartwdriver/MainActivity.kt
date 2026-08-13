package dev.stend003.smartwdriver

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat
import dev.stend003.smartwdriver.core.AppState
import dev.stend003.smartwdriver.core.Settings
import dev.stend003.smartwdriver.service.BridgeService
import dev.stend003.smartwdriver.ui.HomeScreen

class MainActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Settings.init(this)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                Surface(modifier = Modifier.fillMaxSize()) {
                    SmartWDriverApp()
                }
            }
        }
    }
}

private fun requiredPermissions(): List<String> = buildList {
    add(Manifest.permission.ACCESS_FINE_LOCATION)
    if (Build.VERSION.SDK_INT >= 31) {
        add(Manifest.permission.BLUETOOTH_SCAN)
        add(Manifest.permission.BLUETOOTH_CONNECT)
    }
    if (Build.VERSION.SDK_INT >= 33) {
        add(Manifest.permission.POST_NOTIFICATIONS)
    }
}

private fun allGranted(context: Context, perms: List<String>): Boolean =
    perms.all {
        ContextCompat.checkSelfPermission(context, it) == PackageManager.PERMISSION_GRANTED
    }

private fun startBridge(context: Context) {
    val intent = Intent(context, BridgeService::class.java)
    ContextCompat.startForegroundService(context, intent)
}

@Composable
private fun SmartWDriverApp() {
    val context = LocalContext.current
    val permissions = remember { requiredPermissions() }
    val status by AppState.status.collectAsState()
    val running = status != AppState.BridgeStatus.IDLE

    var pendingStart by remember { mutableStateOf(false) }

    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { result ->
        if (pendingStart && result.values.all { it }) {
            startBridge(context)
        }
        pendingStart = false
    }

    val keepScreenOn by AppState.keepScreenOn.collectAsState()
    val activity = context as? MainActivity
    DisposableEffect(keepScreenOn) {
        if (keepScreenOn && activity != null) {
            activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            activity?.window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        onDispose {
            activity?.window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    HomeScreen(
        status = status,
        running = running,
        onToggle = {
            if (running) {
                context.stopService(Intent(context, BridgeService::class.java))
            } else if (allGranted(context, permissions)) {
                startBridge(context)
            } else {
                pendingStart = true
                launcher.launch(permissions.toTypedArray())
            }
        },
        onDeviceSelected = { mac ->
            Settings.deviceMac = mac
            context.stopService(Intent(context, BridgeService::class.java))
            if (allGranted(context, permissions)) {
                startBridge(context)
            }
        }
    )
}
