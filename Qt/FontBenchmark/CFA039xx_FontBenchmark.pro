QT = core
QT += serialport

CONFIG += c++17 cmdline

SOURCES += \
	cfpacketinterface.cpp \
	fifo.cpp \
	main.cpp \
	main_test.cpp

# Default rules for deployment.
qnx: target.path = /tmp/$${TARGET}/bin
else: unix:!android: target.path = /opt/$${TARGET}/bin
!isEmpty(target.path): INSTALLS += target

HEADERS += \
	cfpacketinterface.h \
	fifo.h \
	main_test.h \
	packet_commands.h \
	platform_config.h
