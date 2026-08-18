import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

// ─────────────────────────────────────────────────────────────────────────────
// AlertsPanel — shows alert cards with camera ID, threat level, timestamp.
// Clicking a card expands the AI explanation from Bedrock.
// ─────────────────────────────────────────────────────────────────────────────
Rectangle {
    id: root

    property var alerts: []

    color  : "#141414"
    radius : 8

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
                text      : "Alerts & AI Explanations"
                color     : "#ffffff"
                font {
                    pixelSize : 15
                    bold      : true
                }
            }

            Item { Layout.fillWidth: true }

            // Alert count badge
            Rectangle {
                width  : alertCountText.width + 16
                height : 22
                radius : 11
                color  : "#ef4444"
                visible: root.alerts.length > 0

                Text {
                    id              : alertCountText
                    anchors.centerIn: parent
                    text            : root.alerts.length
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

        // Scrollable alert list
        ScrollView {
            Layout.fillWidth : true
            Layout.fillHeight: true
            clip             : true

            ListView {
                id     : alertList
                model  : root.alerts
                spacing: 8

                delegate: Rectangle {
                    id     : alertCard
                    width  : alertList.width
                    height : cardContent.height + 24
                    color  : alertCard.expanded ? "#1e1e2e" : "#1e1e1e"
                    radius : 6
                    border {
                        color: alertCard.threatColor(modelData.anomaly_reason)
                        width: 1
                    }

                    property bool expanded: false

                    // Threat level → border color
                    function threatColor(reason) {
                        if (!reason) return "#444444"
                        var r = reason.toUpperCase()
                        if (r.indexOf("HIGH") >= 0)   return "#ef4444"
                        if (r.indexOf("MEDIUM") >= 0) return "#f59e0b"
                        return "#22c55e"
                    }

                    ColumnLayout {
                        id      : cardContent
                        anchors {
                            top     : parent.top
                            left    : parent.left
                            right   : parent.right
                            margins : 12
                        }
                        spacing: 8

                        // Top row: camera ID + timestamp
                        RowLayout {
                            Layout.fillWidth: true

                            Text {
                                text      : modelData.camera_id || "Unknown"
                                color     : "#ffffff"
                                font {
                                    pixelSize : 13
                                    bold      : true
                                }
                            }

                            Item { Layout.fillWidth: true }

                            Text {
                                text           : modelData.timestamp
                                               ? modelData.timestamp.substring(0, 19).replace("T", " ")
                                               : ""
                                color          : "#888888"
                                font.pixelSize : 11
                            }
                        }

                        // Anomaly reason
                        Text {
                            Layout.fillWidth  : true
                            text              : modelData.anomaly_reason || "No reason recorded"
                            color             : "#cccccc"
                            font.pixelSize    : 12
                            wrapMode          : Text.WordWrap
                        }

                        // Stats row
                        RowLayout {
                            spacing: 16

                            StatChip {
                                label: "Temp"
                                value: modelData.avg_temperature
                                    ? modelData.avg_temperature + "°C"
                                    : "N/A"
                            }
                            StatChip {
                                label: "People"
                                value: modelData.max_people_count !== undefined
                                    ? String(modelData.max_people_count)
                                    : "N/A"
                            }
                            StatChip {
                                label: "Threat"
                                value: modelData.max_threat_score !== undefined
                                    ? String(modelData.max_threat_score)
                                    : "N/A"
                            }
                        }

                        // AI Explanation (expanded)
                        Rectangle {
                            Layout.fillWidth: true
                            height          : alertCard.expanded ? aiText.height + 16 : 0
                            color           : "#0f0f1a"
                            radius          : 4
                            clip            : true
                            visible         : alertCard.expanded

                            Behavior on height {
                                NumberAnimation { duration: 200 }
                            }

                            Text {
                                id              : aiText
                                anchors {
                                    top         : parent.top
                                    left        : parent.left
                                    right       : parent.right
                                    margins     : 8
                                }
                                text            : modelData.ai_explanation || "No AI explanation available"
                                color           : "#a0a0c0"
                                font.pixelSize  : 12
                                wrapMode        : Text.WordWrap
                            }
                        }

                        // Expand/collapse button
                        Text {
                            text           : alertCard.expanded ? "▲ Hide explanation" : "▼ Show AI explanation"
                            color          : "#6366f1"
                            font.pixelSize : 12

                            MouseArea {
                                anchors.fill: parent
                                onClicked   : alertCard.expanded = !alertCard.expanded
                                cursorShape : Qt.PointingHandCursor
                            }
                        }
                    }

                    // Click whole card to expand too
                    MouseArea {
                        anchors.fill: parent
                        onClicked   : alertCard.expanded = !alertCard.expanded
                        z           : -1
                    }
                }

                // Empty state
                Text {
                    anchors.centerIn : parent
                    visible          : root.alerts.length === 0
                    text             : "No alerts yet"
                    color            : "#555555"
                    font.pixelSize   : 13
                }
            }
        }
    }

    // Inline mini-component for stat chips
    component StatChip: Rectangle {
        property string label: ""
        property string value: ""

        width  : chipRow.width + 12
        height : 22
        radius : 4
        color  : "#2a2a2a"

        Row {
            id      : chipRow
            anchors.centerIn: parent
            spacing : 4

            Text {
                text           : label + ":"
                color          : "#888888"
                font.pixelSize : 11
            }
            Text {
                text           : value
                color          : "#cccccc"
                font.pixelSize : 11
            }
        }
    }
}
