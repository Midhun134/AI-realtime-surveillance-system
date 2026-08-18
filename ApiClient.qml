import QtQuick
import QtWebSockets

// ─────────────────────────────────────────────────────────────────────────────
// ApiClient — all AWS API Gateway communication lives here.
// Other components call functions on this object; they never do HTTP directly.
//
// Usage in main.qml:
//   ApiClient { id: api }
//   Component.onCompleted: api.fetchAlerts()
// ─────────────────────────────────────────────────────────────────────────────
Item {
    id: root

    // ── CONFIG — replace with your actual values after deploying ─────────────
    readonly property string restBase : "https://e4z2xxsfp1.execute-api.ap-south-1.amazonaws.com/surveillance-api-stage"
    readonly property string wsUrl    : "wss://4n5y3jxlb0.execute-api.ap-south-1.amazonaws.com/websocketstage"
    readonly property string apiKey   : "RHqOaPQwU75lcdO7SfvFe67pZbcap5yMaNeuCytr"

    // ── STATE exposed to the UI ───────────────────────────────────────────────
    property bool   wsConnected : false
    property var    alerts      : []       // array of alert objects
    property var    logs        : ({})     // map: streamKey → array of log events
    property var    health      : ({})     // health response object
    property string lastError   : ""

    // ── SIGNALS — panels listen to these ─────────────────────────────────────
    signal alertsUpdated()
    signal logsUpdated(string stream)
    signal healthUpdated()
    signal newAlertPushed(var alert)       // fired on WebSocket push

    // ─────────────────────────────────────────────────────────────────────────
    // Internal helpers
    // ─────────────────────────────────────────────────────────────────────────

    function _buildRequest(path) {
        var xhr = new XMLHttpRequest()
        xhr.open("GET", restBase + path)
        xhr.setRequestHeader("x-api-key", apiKey)
        xhr.setRequestHeader("Content-Type", "application/json")
        return xhr
    }

    // ─────────────────────────────────────────────────────────────────────────
    // Public API
    // ─────────────────────────────────────────────────────────────────────────

    // -- Alerts ---------------------------------------------------------------
    function fetchAlerts(limit) {
        var n   = limit || 20
        var xhr = _buildRequest("/alerts?limit=" + n)
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                var data = JSON.parse(xhr.responseText)
                alerts = data.alerts || []
                alertsUpdated()
            } else {
                lastError = "Alerts fetch failed: " + xhr.status
            }
        }
        xhr.send()
    }

    function fetchAlert(id, callback) {
        var xhr = _buildRequest("/alerts/" + id)
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                callback(JSON.parse(xhr.responseText))
            } else {
                lastError = "Alert detail fetch failed: " + xhr.status
            }
        }
        xhr.send()
    }

    // -- Logs -----------------------------------------------------------------
    // streamKey: "lambda" | "bedrock" | "generator" | "yolo" | "surveillance"
    function fetchLogs(streamKey) {
        var xhr = _buildRequest("/logs/" + streamKey + "?limit=50")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                var data      = JSON.parse(xhr.responseText)
                var existing  = logs
                existing[streamKey] = data.events || []
                logs = existing
                logsUpdated(streamKey)
            } else {
                lastError = "Logs fetch failed (" + streamKey + "): " + xhr.status
            }
        }
        xhr.send()
    }

    // -- Health ---------------------------------------------------------------
    function fetchHealth() {
        var xhr = _buildRequest("/health")
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status === 200) {
                health = JSON.parse(xhr.responseText)
                healthUpdated()
            } else {
                lastError = "Health fetch failed: " + xhr.status
            }
        }
        xhr.send()
    }

    // ─────────────────────────────────────────────────────────────────────────
    // WebSocket
    // ─────────────────────────────────────────────────────────────────────────
    
    WebSocket {
        id: ws
        url   : root.wsUrl
        active: true

        onStatusChanged: {
            if (status === WebSocket.Open) {
                root.wsConnected = true
            } else if (status === WebSocket.Closed || status === WebSocket.Error) {
                root.wsConnected = false
                // Auto-reconnect after 5 seconds
                wsReconnectTimer.restart()
            }
        }

        onTextMessageReceived: function(message) {
            try {
                var payload = JSON.parse(message)
                if (payload.type === "new_alert" && payload.alert) {
                    // Prepend to alerts list so newest is on top
                    var updated = [payload.alert].concat(root.alerts)
                    root.alerts = updated
                    root.newAlertPushed(payload.alert)
                    root.alertsUpdated()
                }
            } catch(e) {
                root.lastError = "WS parse error: " + e
            }
        }
    }

    Timer {
        id: wsReconnectTimer
        interval : 5000
        repeat   : false
        onTriggered: {
            // Toggle active off/on to force reconnect
            ws.active = false
            ws.active = true
        }
    }

    // ─────────────────────────────────────────────────────────────────────────
    // Poll timers — REST fallback refresh
    // ─────────────────────────────────────────────────────────────────────────
    Timer {
        interval : 30000        // 30 seconds
        repeat   : true
        running  : true
        onTriggered: root.fetchAlerts()
    }

    Timer {
        interval : 30000        // 30 seconds
        repeat   : true
        running  : true
        onTriggered: root.fetchHealth()
    }

    Timer {
        interval : 15000        // 15 seconds
        repeat   : true
        running  : true
        onTriggered: {
            root.fetchLogs("lambda")
            root.fetchLogs("bedrock")
            root.fetchLogs("surveillance")
        }
    }
}
