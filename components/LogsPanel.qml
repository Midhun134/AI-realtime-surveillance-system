import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

// ─────────────────────────────────────────────────────────────────────────────
// LogsPanel — CloudWatch log viewer.
// Stream selector tabs at top; log lines scroll below.
// ─────────────────────────────────────────────────────────────────────────────
Rectangle {
    id: root

    property var  logs        : ({})          // map from ApiClient
    property var  onFetchLogs : null          // function(streamKey) from ApiClient

    color  : "#141414"
    radius : 8

    // Stream tabs config
    readonly property var streams: [
        { key: "lambda",       label: "Lambda"       },
        { key: "bedrock",      label: "Bedrock"      },
        { key: "surveillance", label: "Surveillance"  },
    ]

    property int selectedIndex: 0
    property string selectedKey: streams[selectedIndex].key

    // When tab changes, fetch that stream
    onSelectedKeyChanged: {
        if (root.onFetchLogs) root.onFetchLogs(selectedKey)
    }

    ColumnLayout {
        anchors {
            fill    : parent
            margins : 16
        }
        spacing: 12

        // Panel header
        Text {
            text  : "CloudWatch Logs"
            color : "#ffffff"
            font {
                pixelSize : 15
                bold      : true
            }
        }

        // Stream selector tabs
        RowLayout {
            spacing: 4

            Repeater {
                model: root.streams

                Rectangle {
                    width  : tabLabel.width + 20
                    height : 30
                    radius : 4
                    color  : root.selectedIndex === index ? "#2a2a3a" : "transparent"
                    border {
                        color: root.selectedIndex === index ? "#6366f1" : "#333333"
                        width: 1
                    }

                    Text {
                        id              : tabLabel
                        anchors.centerIn: parent
                        text            : modelData.label
                        color           : root.selectedIndex === index ? "#ffffff" : "#888888"
                        font.pixelSize  : 12
                    }

                    MouseArea {
                        anchors.fill: parent
                        onClicked   : root.selectedIndex = index
                        cursorShape : Qt.PointingHandCursor
                    }
                }
            }

            Item { Layout.fillWidth: true }

            // Refresh button
            Rectangle {
                width  : 28
                height : 28
                radius : 4
                color  : refreshArea.containsMouse ? "#2a2a2a" : "transparent"
                border { color: "#333333"; width: 1 }

                Text {
                    anchors.centerIn: parent
                    text            : "↻"
                    color           : "#888888"
                    font.pixelSize  : 16
                }

                MouseArea {
                    id          : refreshArea
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape : Qt.PointingHandCursor
                    onClicked   : {
                        if (root.onFetchLogs) root.onFetchLogs(root.selectedKey)
                    }
                }
            }
        }

        // Divider
        Rectangle {
            Layout.fillWidth: true
            height: 1
            color : "#2a2a2a"
        }

        // Log lines
        ScrollView {
            Layout.fillWidth : true
            Layout.fillHeight: true
            clip             : true

            ListView {
                id     : logList
                model  : root.logs[root.selectedKey] || []
                spacing: 2

                // Auto-scroll to bottom on new events
                onCountChanged: Qt.callLater(function() {
                    logList.positionViewAtEnd()
                })

                delegate: Rectangle {
                    width  : logList.width
                    height : logRow.height + 8
                    color  : index % 2 === 0 ? "#1a1a1a" : "#161616"
                    radius : 3

                    RowLayout {
                        id      : logRow
                        anchors {
                            left    : parent.left
                            right   : parent.right
                            top     : parent.top
                            margins : 6
                        }
                        spacing: 8

                        // Timestamp
                        Text {
                            text           : modelData.datetime_utc
                                           ? modelData.datetime_utc.substring(11, 19)
                                           : ""
                            color          : "#555555"
                            font {
                                pixelSize : 11
                                family    : "Courier New"
                            }
                        }

                        // Level badge
                        Rectangle {
                            width  : levelText.width + 8
                            height : 16
                            radius : 3
                            color  : levelColor(modelData.data ? modelData.data.level : "")

                            Text {
                                id              : levelText
                                anchors.centerIn: parent
                                text            : modelData.data ? (modelData.data.level || "LOG") : "LOG"
                                color           : "#ffffff"
                                font.pixelSize  : 10
                            }
                        }

                        // Message
                        Text {
                            Layout.fillWidth: true
                            text            : modelData.data
                                            ? (modelData.data.message || modelData.data.raw || "")
                                            : ""
                            color           : "#cccccc"
                            font {
                                pixelSize : 11
                                family    : "Courier New"
                            }
                            wrapMode        : Text.WordWrap
                        }
                    }
                }

                // Empty state
                Text {
                    anchors.centerIn : parent
                    visible          : (root.logs[root.selectedKey] || []).length === 0
                    text             : "No log events"
                    color            : "#555555"
                    font.pixelSize   : 13
                }
            }
        }
    }

    function levelColor(level) {
        switch ((level || "").toUpperCase()) {
            case "ERROR":
            case "CRITICAL": return "#7f1d1d"
            case "WARN":
            case "WARNING":  return "#78350f"
            case "INFO":     return "#1e3a5f"
            default:         return "#1f2937"
        }
    }
}
