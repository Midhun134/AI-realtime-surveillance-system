cmake_minimum_required(VERSION 3.16)
project(SurveillanceDashboard VERSION 1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(Qt6 REQUIRED COMPONENTS Core Gui Qml Quick QuickControls2 WebSockets Network)

qt_standard_project_setup()

qt_add_executable(SurveillanceDashboard
    main.cpp
)

qt_add_qml_module(SurveillanceDashboard
    URI SurveillanceDashboard
    VERSION 1.0
    QML_FILES
        main.qml
        ApiClient.qml
        components/HeaderBar.qml
        components/AlertsPanel.qml
        components/LogsPanel.qml
        components/HealthPanel.qml
)

target_link_libraries(SurveillanceDashboard PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::Qml
    Qt6::Quick
    Qt6::QuickControls2
    Qt6::WebSockets
    Qt6::Network
)

set_target_properties(SurveillanceDashboard PROPERTIES
    WIN32_EXECUTABLE TRUE
)
