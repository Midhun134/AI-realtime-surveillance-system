import QtQuick
import QtQuick.Layouts

// ─────────────────────────────────────────────────────────────────────────────
// HeaderBar — top bar showing dashboard title and live WS connection status
// ─────────────────────────────────────────────────────────────────────────────
Rectangle {
    id: root

    property bool wsConnected: false

    height : 56
    color  : "#1a1a1a"

    // Bottom border line
    Rectangle {
        anchors.bottom : parent.bottom
        width          : parent.width
        height         : 1
        color          : "#333333"
    }

    RowLayout {
        anchors {
            fill           : parent
            leftMargin     : 24
            rightMargin    : 24
        }
        spacing: 0

        // Title
        Text {
            text  : "AI Surveillance Dashboard"
            color : "#ffffff"
            font {
                pixelSize : 18
                bold      : true
            }
        }

        Item { Layout.fillWidth: true }   // spacer

        // WebSocket status indicator
        Row {
            spacing: 8

            // Dot
            Rectangle {
                width  : 10
                height : 10
                radius : 5
                anchors.verticalCenter: parent.verticalCenter
                color  : root.wsConnected ? "#22c55e" : "#ef4444"   // green / red

                // Pulse animation when connected
                SequentialAnimation on opacity {
                    running : root.wsConnected
                    loops   : Animation.Infinite
                    NumberAnimation { to: 0.4; duration: 800 }
                    NumberAnimation { to: 1.0; duration: 800 }
                }
            }

            Text {
                text  : root.wsConnected ? "Live" : "Disconnected"
                color : root.wsConnected ? "#22c55e" : "#ef4444"
                font.pixelSize: 13
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
