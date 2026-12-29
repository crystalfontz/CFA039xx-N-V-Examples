#ifndef MAIN_TEST_H
#define MAIN_TEST_H

#include <QObject>
#include <QCoreApplication>
#include "cfpacketinterface.h"

class MainTest : public QObject
{
	Q_OBJECT
public:
	explicit MainTest(QCoreApplication *parent = nullptr);
private:
	QCoreApplication	*parent;
	void end(bool ok, QString msg);
	void logOutput(QString msg, bool newLine=true);

	void delay(int millisecondsToWait);

	cfPacketInterface	*packetInterface;
	bool				moduleError; //set if the module returns an error packet

signals:

public slots:
	void run(void);
	void incomingPacket(quint64 packetCount);
};

#endif // MAIN_TEST_H
