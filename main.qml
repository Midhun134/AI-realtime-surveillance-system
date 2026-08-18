pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import "components"

ApplicationWindow {
    id: root

    title: "AI Surveillance Dashboard"
    width: 1400
    height: 900
    minimumWidth: 1100
    minimumHeight: 700
    visible: true
    color: "#0d0d0d"

    property bool flashActive: false
    property bool loggedIn: false

    // TEMP test credentials — replace with real auth later
    readonly property string validUsername: "admin"
    readonly property string validPassword: "admin123"

    ApiClient {
        id: api

        onAlertsUpdated: alertsPanel.alerts = api.alerts
        onHealthUpdated: healthPanel.health = api.health
        onLogsUpdated: function(stream) { logsPanel.logs = api.logs }

        onNewAlertPushed: function(alert) {
            flashTimer.restart()
        }
    }

    function loginSucceeded() {
        root.loggedIn = true
        api.fetchAlerts()
        api.fetchHealth()
        api.fetchLogs("lambda")
        api.fetchLogs("bedrock")
        api.fetchLogs("surveillance")
    }

    Timer {
        id: flashTimer
        interval: 1500
        onTriggered: root.flashActive = false
        onRunningChanged: if (running) root.flashActive = true
    }

    StackLayout {
        id: pages
        anchors.fill: parent
        currentIndex: 0

        Item {
            id: homePage

            Rectangle {
                anchors.fill: parent
                color: root.flashActive ? "#101225" : "#0d0d0d"

                Behavior on color { ColorAnimation { duration: 300 } }
            }

            Repeater {
                model: 18

                Rectangle {
                    required property int index

                    width: 1
                    height: parent.height
                    x: index * parent.width / 18
                    color: "#1b1b1b"
                    opacity: 0.55
                }
            }

            Repeater {
                model: 12

                Rectangle {
                    required property int index

                    width: parent.width
                    height: 1
                    y: index * parent.height / 12
                    color: "#1b1b1b"
                    opacity: 0.55
                }
            }

            Canvas {
                anchors.fill: parent
                opacity: 0.35

                onPaint: {
                    var ctx = getContext("2d")
                    ctx.clearRect(0, 0, width, height)
                    ctx.strokeStyle = "#334155"
                    ctx.lineWidth = 1

                    var points = [
                        [width * 0.18, height * 0.28],
                        [width * 0.31, height * 0.38],
                        [width * 0.45, height * 0.26],
                        [width * 0.62, height * 0.36],
                        [width * 0.76, height * 0.24],
                        [width * 0.84, height * 0.52],
                        [width * 0.66, height * 0.68],
                        [width * 0.48, height * 0.58],
                        [width * 0.30, height * 0.72],
                        [width * 0.16, height * 0.54]
                    ]

                    ctx.beginPath()
                    for (var i = 0; i < points.length; ++i) {
                        if (i === 0) ctx.moveTo(points[i][0], points[i][1])
                        else ctx.lineTo(points[i][0], points[i][1])
                    }
                    ctx.stroke()

                    ctx.fillStyle = "#64748b"
                    for (var j = 0; j < points.length; ++j) {
                        ctx.beginPath()
                        ctx.arc(points[j][0], points[j][1], 3, 0, Math.PI * 2)
                        ctx.fill()
                    }
                }
            }

            LiveStatus {
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.topMargin: 26
                anchors.rightMargin: 30
                wsConnected: api.wsConnected
            }

            ColumnLayout {
                anchors.centerIn: parent
                width: Math.min(parent.width * 0.72, 820)
                spacing: 34

                Text {
                    Layout.fillWidth: true
                    text: "AI Surveillance Dashboard"
                    color: "#ffffff"
                    horizontalAlignment: Text.AlignHCenter
                    font.pixelSize: 54
                    font.bold: true
                    wrapMode: Text.WordWrap
                }

                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: 280
                    Layout.preferredHeight: 2
                    color: "#475569"
                }

                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    spacing: 14

                    HomeButton {
                        label: "View Logs"
                        detail: "Lambda, Bedrock, Surveillance"
                        onClicked: pages.currentIndex = 1
                    }

                    HomeButton {
                        label: "View Health"
                        detail: "Service and EC2 status"
                        onClicked: pages.currentIndex = 2
                    }

                    HomeButton {
                        label: "View Alerts"
                        detail: "AI explanations"
                        highlight: root.flashActive || api.alerts.length > 0
                        onClicked: pages.currentIndex = 3
                    }
                }
            }
        }

        PageShell {
            titleText: "CloudWatch Logs"
            onGoHome: pages.currentIndex = 0

            LogsPanel {
                id: logsPanel
                anchors.fill: parent
                anchors.margins: 18
                logs: ({})
                onFetchLogs: function(key) { api.fetchLogs(key) }
            }
        }

        PageShell {
            titleText: "Service Health"
            onGoHome: pages.currentIndex = 0

            HealthPanel {
                id: healthPanel
                anchors.fill: parent
                anchors.margins: 18
                health: ({})
            }
        }

        PageShell {
            titleText: "Alerts & AI Explanation"
            onGoHome: pages.currentIndex = 0

            AlertsPanel {
                id: alertsPanel
                anchors.fill: parent
                anchors.margins: 18
                alerts: []
            }
        }
    }
    LoginScreen {
        id: loginScreen
        anchors.fill: parent
        visible: !root.loggedIn
        z: 20
        onSubmitted: function(username, password) {
            if (username === root.validUsername && password === root.validPassword) {
                loginScreen.text = ""
                root.loginSucceeded()
            } else {
                loginScreen.text = "Invalid username or password"
            }
        }
    }

    Rectangle {
        id: errorToast
        anchors {
            bottom: parent.bottom
            horizontalCenter: parent.horizontalCenter
            bottomMargin: 20
        }
        width: errorText.width + 32
        height: 36
        radius: 18
        color: "#7f1d1d"
        visible: api.lastError !== ""
        opacity: visible ? 1 : 0
        z: 10

        Behavior on opacity { NumberAnimation { duration: 300 } }

        Text {
            id: errorText
            anchors.centerIn: parent
            text: api.lastError
            color: "#fca5a5"
            font.pixelSize: 12
        }

        Timer {
            interval: 4000
            running: errorToast.visible
            onTriggered: api.lastError = ""
        }

        MouseArea {
            anchors.fill: parent
            onClicked: api.lastError = ""
        }
    }

    component PageShell: Item {
        id: shell // ← This component is now named "shell"

        property string titleText: ""
        signal goHome()
        default property alias content: contentHost.data

        Rectangle {
            anchors.fill: parent
            color: "#0d0d0d"
        }

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 58
                color: "#171717"

                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 1
                    color: "#2f2f2f"
                }

                RowLayout {
                    anchors {
                        fill: parent
                        leftMargin: 20
                        rightMargin: 24
                    }
                    spacing: 14

                    Rectangle {
                        Layout.preferredWidth: 92
                        Layout.preferredHeight: 32
                        radius: 5
                        color: backArea.containsMouse ? "#262626" : "#1f1f1f"
                        border.color: "#3a3a3a"
                        border.width: 1

                        Text {
                            anchors.centerIn: parent
                            text: "< Home"
                            color: "#dddddd"
                            font.pixelSize: 12
                        }

                        MouseArea {
                            id: backArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: shell.goHome()
                        }
                    }

                    Text {
                        text: shell.titleText
                        color: "#ffffff"
                        font.pixelSize: 17
                        font.bold: true
                    }

                    Item { Layout.fillWidth: true }

                    LiveStatus {
                        wsConnected: api.wsConnected
                    }
                }
            }

            Item {
                id: contentHost
                Layout.fillWidth: true
                Layout.fillHeight: true
            }
        }
    }

    component LiveStatus: Row {
        id: statusRoot

        property bool wsConnected: false

        spacing: 8

        Rectangle {
            width: 10
            height: 10
            radius: 5
            anchors.verticalCenter: parent.verticalCenter
            color: statusRoot.wsConnected ? "#22c55e" : "#ef4444"

            SequentialAnimation on opacity {
                running: statusRoot.wsConnected
                loops: Animation.Infinite
                NumberAnimation { to: 0.4; duration: 800 }
                NumberAnimation { to: 1.0; duration: 800 }
            }
        }

        Text {
            text: statusRoot.wsConnected ? "Live" : "Disconnected"
            color: statusRoot.wsConnected ? "#22c55e" : "#ef4444"
            font.pixelSize: 13
            anchors.verticalCenter: parent.verticalCenter
        }
    }

    component HomeButton: Rectangle {
        id: buttonRoot

        property string label: ""
        property string detail: ""
        property bool highlight: false
        signal clicked()

        Layout.preferredWidth: 220
        Layout.preferredHeight: 88
        radius: 7
        color: buttonArea.containsMouse ? "#232323" : "#181818"
        border.color: highlight ? "#ef4444" : buttonArea.containsMouse ? "#64748b" : "#333333"
        border.width: 1

        Column {
            anchors.centerIn: parent
            width: parent.width - 28
            spacing: 8

            Text {
                width: parent.width
                text: buttonRoot.label
                color: "#ffffff"
                horizontalAlignment: Text.AlignHCenter
                font.pixelSize: 15
                font.bold: true
                elide: Text.ElideRight
            }

            Text {
                width: parent.width
                text: buttonRoot.detail
                color: "#9ca3af"
                horizontalAlignment: Text.AlignHCenter
                font.pixelSize: 11
                wrapMode: Text.WordWrap
            }
        }

        MouseArea {
            id: buttonArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: buttonRoot.clicked()
        }
    }
    component LoginScreen: Item {
        id: loginRoot

        signal submitted(string username, string password)
        property alias text: errorLabel.text

        Rectangle {
            anchors.fill: parent
            color: "#0d0d0d"
        }

        Rectangle {
            anchors.centerIn: parent
            width: 360
            height: 320
            radius: 10
            color: "#171717"
            border.color: "#2f2f2f"
            border.width: 1

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 32
                spacing: 18

                Text {
                    Layout.fillWidth: true
                    text: "AI Surveillance Dashboard"
                    color: "#ffffff"
                    font.pixelSize: 18
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }

                Text {
                    Layout.fillWidth: true
                    text: "Sign in to continue"
                    color: "#9ca3af"
                    font.pixelSize: 12
                    horizontalAlignment: Text.AlignHCenter
                }

                TextField {
                    id: userField
                    Layout.fillWidth: true
                    placeholderText: "Username"
                    color: "#ffffff"
                    placeholderTextColor: "#6b7280"
                    background: Rectangle {
                        color: "#1f1f1f"
                        radius: 5
                        border.color: "#3a3a3a"
                        border.width: 1
                    }
                }

                TextField {
                    id: passField
                    Layout.fillWidth: true
                    placeholderText: "Password"
                    echoMode: TextInput.Password
                    color: "#ffffff"
                    placeholderTextColor: "#6b7280"
                    background: Rectangle {
                        color: "#1f1f1f"
                        radius: 5
                        border.color: "#3a3a3a"
                        border.width: 1
                    }
                    Keys.onReturnPressed: loginButton.clicked()
                }

                Text {
                    id: errorLabel
                    Layout.fillWidth: true
                    color: "#fca5a5"
                    font.pixelSize: 12
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    visible: text !== ""
                }

                Rectangle {
                    id: loginButton
                    Layout.fillWidth: true
                    Layout.preferredHeight: 38
                    radius: 6
                    color: loginArea.containsMouse ? "#2563eb" : "#1d4ed8"

                    signal clicked()
                    onClicked: loginRoot.submitted(userField.text, passField.text)

                    Text {
                        anchors.centerIn: parent
                        text: "Sign In"
                        color: "#ffffff"
                        font.pixelSize: 14
                        font.bold: true
                    }

                    MouseArea {
                        id: loginArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: loginButton.clicked()
                    }
                }
            }
        }
    }
}

