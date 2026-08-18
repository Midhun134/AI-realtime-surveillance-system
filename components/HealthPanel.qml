import QtQuick
import QtQuick.Layouts

// ─────────────────────────────────────────────────────────────────────────────
// HealthPanel — shows health cards for each EC2 service.
// Green = healthy, red = degraded, grey = unknown.
// ─────────────────────────────────────────────────────────────────────────────
Rectangle {
    id: root

    property var health: ({})     // full health object from ApiClient

    color  : "#141414"
    radius : 8

    // Flatten health.services into a list for the repeater
    readonly property var serviceList: {
        var s = root.health.services || {}
        return [
            { name: "streamer",     label: "Streamer EC2",     icon: "📡", data: s.streamer     || {} },
            { name: "yolo",         label: "YOLO EC2",         icon: "👁",  data: s.yolo         || {} },
            { name: "surveillance", label: "Surveillance EC2",  icon: "🖥",  data: s.surveillance || {} },
        ]
    }

    ColumnLayout {
        anchors {
            fill    : parent
            margins : 16
        }
        spacing: 12

        // Panel header
        RowLayout {
            Layout.fillWidth: true

            Text {
                text  : "Service Health"
                color : "#ffffff"
                font {
                    pixelSize : 15
                    bold      : true
                }
            }

            Item { Layout.fillWidth: true }

            // Overall status badge
            Rectangle {
                width  : overallText.width + 16
                height : 22
                radius : 11
                color  : root.health.overall_healthy === true
                       ? "#14532d"
                       : root.health.overall_healthy === false
                         ? "#7f1d1d"
                         : "#1f2937"

                Text {
                    id              : overallText
                    anchors.centerIn: parent
                    text            : root.health.overall_healthy === true
                                    ? "All Healthy"
                                    : root.health.overall_healthy === false
                                      ? "Degraded"
                                      : "Unknown"
                    color           : "#ffffff"
                    font.pixelSize  : 12
                }
            }
        }

        // Divider
        Rectangle {
            Layout.fillWidth: true
            height: 1
            color : "#2a2a2a"
        }

        // Service cards
        Repeater {
            model: root.serviceList

            Rectangle {
                Layout.fillWidth: true
                height : serviceCardContent.height + 24
                color  : "#1e1e1e"
                radius : 6
                border {
                    color: modelData.data.healthy === true
                         ? "#22c55e"
                         : modelData.data.healthy === false
                           ? "#ef4444"
                           : "#444444"
                    width: 1
                }

                ColumnLayout {
                    id      : serviceCardContent
                    anchors {
                        top   : parent.top
                        left  : parent.left
                        right : parent.right
                        margins: 12
                    }
                    spacing: 8

                    // Service name + status dot
                    RowLayout {
                        Layout.fillWidth: true

                        Text {
                            text           : modelData.icon + "  " + modelData.label
                            color          : "#ffffff"
                            font {
                                pixelSize : 13
                                bold      : true
                            }
                        }

                        Item { Layout.fillWidth: true }

                        // Status pill
                        Rectangle {
                            width  : stateText.width + 12
                            height : 20
                            radius : 10
                            color  : stateColor(modelData.data.state)

                            Text {
                                id              : stateText
                                anchors.centerIn: parent
                                text            : (modelData.data.state || "unknown").toUpperCase()
                                color           : "#ffffff"
                                font.pixelSize  : 10
                            }
                        }
                    }

                    // Status checks row
                    RowLayout {
                        spacing: 16

                        StatusCheck {
                            label  : "Instance"
                            status : modelData.data.instance_status || "unknown"
                        }
                        StatusCheck {
                            label  : "System"
                            status : modelData.data.system_status || "unknown"
                        }
                    }

                    // Alarms (if any)
                    Repeater {
                        model: modelData.data.alarms || []

                        Rectangle {
                            Layout.fillWidth: true
                            height          : alarmText.height + 10
                            color           : modelData.state === "ALARM" ? "#3b1515" : "#1a2a1a"
                            radius          : 4

                            Text {
                                id      : alarmText
                                anchors {
                                    left    : parent.left
                                    right   : parent.right
                                    top     : parent.top
                                    margins : 6
                                }
                                text           : "⚠ " + modelData.alarm_name
                                             + "  [" + modelData.state + "]"
                                color          : modelData.state === "ALARM" ? "#fca5a5" : "#86efac"
                                font.pixelSize : 11
                                wrapMode       : Text.WordWrap
                            }
                        }
                    }

                    // Instance ID (subtle)
                    Text {
                        text           : modelData.data.instance_id || ""
                        color          : "#444444"
                        font {
                            pixelSize : 10
                            family    : "Courier New"
                        }
                    }
                }
            }
        }

        // Empty state
        Text {
            Layout.alignment  : Qt.AlignHCenter
            visible           : Object.keys(root.health).length === 0
            text              : "Health data not yet loaded"
            color             : "#555555"
            font.pixelSize    : 13
        }

        Item { Layout.fillHeight: true }    // push cards to top
    }

    // Inline mini-component for instance/system status check indicator
    component StatusCheck: Row {
        property string label : ""
        property string status: "unknown"

        spacing: 4

        Rectangle {
            width  : 8
            height : 8
            radius : 4
            anchors.verticalCenter: parent.verticalCenter
            color  : status === "ok"      ? "#22c55e"
                   : status === "impaired"? "#ef4444"
                   : "#555555"
        }

        Text {
            text           : label + ": " + status
            color          : "#888888"
            font.pixelSize : 11
        }
    }

    function stateColor(state) {
        switch ((state || "").toLowerCase()) {
            case "running"  : return "#14532d"
            case "stopped"  : return "#7f1d1d"
            case "pending"  : return "#78350f"
            default         : return "#1f2937"
        }
    }
}
