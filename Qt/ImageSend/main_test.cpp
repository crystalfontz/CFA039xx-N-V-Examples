#include "main_test.h"
#include <QRandomGenerator>
#include <QTextStream>
#include <QTime>

#define BITMAP_X 32
#define BITMAP_Y 32

MainTest::MainTest(QCoreApplication *parent)
	: QObject{parent}
{
	this->parent = parent;
	packetInterface = NULL;
	moduleError = false;
}

void MainTest::run(void)
{
	QStringList args(parent->arguments());

	//args
	int arg_count = args.size();
	if (arg_count != 2)
	{
		end(false, tr("Invalid command line options: %1 /dev/ttyXXX").arg(args.at(0)));
		return;
	}
	QString comPort = args.at(1);

	//setup the packet interface (and com port)
	packetInterface = new cfPacketInterface(this, comPort, 115200);
	if (packetInterface->open() != true)
	{
		end(false, tr("Could not open cf packet interface!"));
		return;
	}
	logOutput(tr("Packet interface & serial port %1 is open").arg(comPort));
	connect(packetInterface, SIGNAL(readyRead(quint64)), this, SLOT(incomingPacket(quint64)));

	Serpak_Packet_t packet;
	bool sent;
	uint32_t bitmap[BITMAP_X*BITMAP_Y];

	//create ARGB8888 bitmap
	for (int y = 0; y < BITMAP_Y; y++)
		for (int x = 0; x < BITMAP_X; x++)
			bitmap[x + (y * BITMAP_X)] = QRandomGenerator::global()->generate();

	//send it
	packet.Command = PCMD3_IMAGE_PORTAL;
	packet.Data[0] = SCMD3_IMAGE_FROMHOST;
	packet.Data[1] = 51; //id
	packet.Data[2] = 0; //options
	packet.Data[3] = 0; //x
	packet.Data[4] = 0; //x
	packet.Data[5] = 0; //y
	packet.Data[6] = 0; //y
	packet.Data[7] = 10; //z
	packet.Data[8] = 0; //touch
	packet.Data[9] = 4; //ARGB8888
	packet.Data[10] = BITMAP_X & 0xff; //w
	packet.Data[11] = (BITMAP_X>>8) & 0xff; //w
	packet.Data[12] = BITMAP_Y & 0xff; //h
	packet.Data[13] = (BITMAP_Y>>8) & 0xff; //h
	uint32_t isize = BITMAP_X*BITMAP_Y*4; //4-bytes/pixel
	packet.Data[14] = isize & 0xff;
	packet.Data[15] = (isize>>8) & 0xff;
	packet.Data[16] = (isize>>16) & 0xff;
	packet.Data[17] = (isize>>24) & 0xff;
	packet.Length = 18;
	sent = packetInterface->sendPacket(&packet);

	//send raw data
	if (sent)
		sent = packetInterface->sendRawData((uint8_t*)bitmap, isize);
	if (sent)
		sent = packetInterface->waitForSent(1000 + (isize / 10)); //115200 baud = ~11 bytes/ms
	if (sent)
		logOutput("PCMD3_IMAGE_PORTAL SCMD3_IMAGE_FROMHOST sent");
	//allow time for the module to respond
	delay(500);

	//cleanup
	packetInterface->close();
	delete packetInterface;
	//done
	if (! sent)
		end(false, tr("Image send failed!"));
	else if (moduleError)
		end(false, tr("Module returned an error!"));
	else
		end(true, tr("Finished."));
	return;
}

void MainTest::delay(int millisecondsToWait)
{
	QTime dieTime = QTime::currentTime().addMSecs(millisecondsToWait);
	while (QTime::currentTime() < dieTime)
		QCoreApplication::processEvents(QEventLoop::AllEvents, 100);
}

void MainTest::end(bool ok, QString msg)
{
	if (!msg.isEmpty())
		logOutput(msg);
	logOutput(tr("Exiting."));
	if (ok)
		qApp->exit(0);
	else
		qApp->exit(1);
}

void MainTest::logOutput(QString msg, bool newLine)
{
	QTextStream qout(stdout);
	if (newLine)
		qout << msg << Qt::endl;
	else
		qout << msg;
}

///////////////////////////////////////////////////////////

void MainTest::incomingPacket(quint64 packetCount)
{
	//incoming packet
	Serpak_Packet_t incoming;
	while (packetInterface->readPacket(&incoming) != false)
	{
		logOutput(tr("Incoming packet - %1 %2").arg(incoming.Command).arg(incoming.Length));
		if ((incoming.Command & 0xC0) == PCMD_ERROR)
			moduleError = true;
	}
	(void)packetCount;
}
