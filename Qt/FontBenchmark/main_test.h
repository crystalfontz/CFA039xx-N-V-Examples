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

	bool sendPacketLog(Serpak_Packet_t *packet, Serpak_Packet_t *ret = NULL, int wait = 1000, quint64 *etime = NULL);
	void delay(int millisecondsToWait);

	cfPacketInterface	*packetInterface;

signals:

public slots:
	void run(void);
	void incomingPacket(quint64 packetCount);
};

#endif // MAIN_TEST_H
