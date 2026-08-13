package dev.stend003.smartwdriver.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Card
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.unit.dp
import dev.stend003.smartwdriver.core.AppState
import java.util.Locale

@Composable
fun FixCard(modifier: Modifier = Modifier) {
    val location by AppState.lastLocation.collectAsState()
    val satellites by AppState.satellites.collectAsState()
    val usedInFix by AppState.usedInFix.collectAsState()
    val hasFix by AppState.hasFix.collectAsState()

    Card(modifier = modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Fix", style = MaterialTheme.typography.titleMedium)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val dotColor = if (hasFix) Color(0xFF4CAF50)
                    else MaterialTheme.colorScheme.onSurfaceVariant
                    Box(
                        modifier = Modifier
                            .size(10.dp)
                            .background(dotColor, CircleShape)
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(
                        if (hasFix) "FIX" else "no fix",
                        style = MaterialTheme.typography.bodyMedium,
                        color = if (hasFix) Color(0xFF4CAF50)
                        else MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
            Spacer(Modifier.height(8.dp))

            if (location != null && hasFix) {
                val loc = location!!
                StatRow("Latitude", coord(loc.latitude, 'N', 'S'))
                StatRow("Longitude", coord(loc.longitude, 'E', 'W'))
                StatRow("Altitude", if (loc.hasAltitude()) fmt("%.0f m", loc.altitude) else "—")
                StatRow("Speed", if (loc.hasSpeed()) fmt("%.1f km/h", loc.speed * 3.6) else "—")
                if (loc.hasBearing()) {
                    StatRow("Heading", fmt("%.0f°", loc.bearing)) {
                        CompassArrow(loc.bearing)
                    }
                } else {
                    StatRow("Heading", "—")
                }
                StatRow("Accuracy", if (loc.hasAccuracy()) fmt("± %.0f m", loc.accuracy) else "—")
            } else {
                Text("waiting for fix…", style = MaterialTheme.typography.bodyMedium)
            }

            Spacer(Modifier.height(12.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text("Satellites", style = MaterialTheme.typography.bodyMedium)
                Text("$usedInFix/$satellites", style = MaterialTheme.typography.bodyMedium)
            }
            Spacer(Modifier.height(4.dp))
            LinearProgressIndicator(
                progress = { if (satellites > 0) usedInFix.toFloat() / satellites else 0f },
                modifier = Modifier.fillMaxWidth()
            )
        }
    }
}

@Composable
private fun StatRow(
    label: String,
    value: String,
    trailing: (@Composable () -> Unit)? = null
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 2.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(label, style = MaterialTheme.typography.bodyMedium)
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (trailing != null) {
                trailing()
                Spacer(Modifier.width(6.dp))
            }
            Text(value, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

@Composable
private fun CompassArrow(bearingDeg: Float) {
    val color = MaterialTheme.colorScheme.primary
    Canvas(modifier = Modifier.size(14.dp)) {
        val w = size.width
        val h = size.height
        val path = Path().apply {
            moveTo(w / 2f, 0f)
            lineTo(0f, h)
            lineTo(w / 2f, h * 0.6f)
            lineTo(w, h)
            close()
        }
        rotate(bearingDeg, pivot = Offset(w / 2f, h / 2f)) {
            drawPath(path, color)
        }
    }
}

private fun coord(value: Double, pos: Char, neg: Char): String {
    val h = if (value >= 0) pos else neg
    return fmt("%.6f° %s", Math.abs(value), h)
}

private fun fmt(format: String, vararg args: Any): String =
    String.format(Locale.US, format, *args)
