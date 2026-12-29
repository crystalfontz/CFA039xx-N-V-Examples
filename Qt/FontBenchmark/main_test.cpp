#include "main_test.h"
#include <stdio.h>
#include <QTextStream>
#include <QTime>

//////////////////////////////////////////////////////////////

//benchmark options
#define FONTS_ON_MICROSD //load fonts from b:\fonts (microSD), comment out to use a:\ (see fontList)
#define TEST_LOOPS 24 //font sizes tested per font, 10 to 240 in steps of 10 (24 is max)
#define BIG_LOOPS 1 //times to repeat the whole benchmark
//#define ENABLE_BG_VIDEO //play a video behind the text, needs cflogobg.avi on the module

//////////////////////////////////////////////////////////////

#ifdef FONTS_ON_MICROSD
const QString fontList[] = {
	"inbuilt",
	"b:\\fonts\\Chocolate.ttf",
	"b:\\fonts\\JetBrainsMonoNL-LightItalic.ttf",
	"b:\\fonts\\SourceCodePro-Black.ttf",
	"b:\\fonts\\comicz.ttf",
	"b:\\fonts\\CascadiaCode.ttf",
	"b:\\fonts\\NotoSerif-Condensed.ttf",
	"b:\\fonts\\micross.ttf",
	"b:\\fonts\\arial.ttf",
	"b:\\fonts\\Nirmala.ttf"
};
#else
const QString fontList[] = {
	"inbuilt",
	"a:\\Chocolate.ttf",
	"a:\\JetBrainsMonoNL-LightItalic.ttf",
	"a:\\SourceCodePro-Black.ttf",
	"a:\\comicz.ttf",
	"a:\\CascadiaCode.ttf",
	"a:\\NotoSerif-Condensed.ttf",
	"a:\\micross.ttf",
	"a:\\arial.ttf",
	"a:\\Nirmala.ttf"
};
#endif
#define FONTLIST_COUNT ((int)(sizeof(fontList) / sizeof(fontList[0])))

MainTest::MainTest(QCoreApplication *parent) : QObject{ parent }
{
	this->parent = parent;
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

	//do module setup
	Serpak_Packet_t packet;
	Serpak_Packet_t ret;
	uint32_t packetCount = 0;
	QList<QString> results;

	for (int b = 0; b < BIG_LOOPS; b++)
	{
		//clear
		logOutput("BIG LOOP CLEAR");
		packet.Command = PCMD2_CLEAR_LCD;
		packet.Length = 0;
		sendPacketLog(&packet, &ret, 1000);
		//unload all fonts
		for (int j = 0; j < 16; j++)
		{
			//unload font
			packet.Command = PCMD3_TTFONT_PORTAL;
			packet.Data[0] = SCMD3_TTFONT_UNLOAD;
			packet.Data[1] = j + 1;
			packet.Length = 2;
			sendPacketLog(&packet, &ret, 1000);
			packetCount++;
		}
		delay(50);

		//testing loop
		for (int fontNum = 0; fontNum < FONTLIST_COUNT; fontNum++)
		{
			//clear
			logOutput("TESTING LOOP CLEAR");
			packet.Command = PCMD2_CLEAR_LCD;
			packet.Length = 0;
			sendPacketLog(&packet, &ret, 1000);
			packetCount++;
			delay(50);

#ifdef ENABLE_BG_VIDEO
			//video
			packet.Command = PCMD3_VIDEO_PORTAL;
			packet.Data[0] = SCMD3_VIDEO_LOAD;
			packet.Data[1] = 1; //id
			packet.Data[2] = 1; //option=play
			packet.Data[3] = 0; //x
			packet.Data[4] = 0; //x
			packet.Data[5] = 0; //y
			packet.Data[6] = 0; //y
			packet.Data[7] = 1; //z
			packet.Data[8] = 0; //touch
			packet.Data[9] = 0; //start frame
			packet.Data[10] = 0; //start frame
			packet.Data[11] = 0; //end frame
			packet.Data[12] = 0; //end frame
			packet.Data[13] = 0; //loops
			packet.Length = 14;
			packet.Length += snprintf((char *)&packet.Data[14], sizeof(packet.Data) - 14, "cflogobg.avi");
			sendPacketLog(&packet, &ret, 1000);
			packetCount++;
#endif

			if (fontNum != 0)
			{
				//unload font
				packet.Command = PCMD3_TTFONT_PORTAL;
				packet.Data[0] = SCMD3_TTFONT_UNLOAD;
				packet.Data[1] = 1;
				packet.Length = 2;
				sendPacketLog(&packet, &ret, 1000);
				packetCount++;
				//load font
				packet.Command = PCMD3_TTFONT_PORTAL;
				packet.Data[0] = SCMD3_TTFONT_LOAD;
				packet.Data[1] = 1;
				packet.Data[2] = 0; //options (0=preload, 1=stream)
				packet.Length = 3;
				packet.Length +=
						snprintf((char *)&packet.Data[3], sizeof(packet.Data) - 3, "%s", fontList[fontNum].toUtf8().constData());
				packetCount++;
				if (! sendPacketLog(&packet, &ret, 5000))
				{
					//dont benchmark the wrong font
					logOutput(tr("FONT LOAD FAILED: %1").arg(fontList[fontNum]));
					results.append(tr("%1;;;;load failed").arg(fontList[fontNum]));
					continue;
				}
			}
			//change font
			logOutput(tr("FONT CHANGE = %1").arg(fontNum));
			packet.Command = PCMD2_GFX_PORTAL;
			packet.Data[0] = SCMD3_GFX_OBJ_FONTSLOT;
			packet.Data[1] = 0; //id
			if (fontNum == 0)
				packet.Data[2] = 0; //font id
			else
				packet.Data[2] = 1; //font id
			packet.Length = 3;
			sendPacketLog(&packet, &ret, 1000);
			packetCount++;
			//change font color
			packet.Command = PCMD2_GFX_PORTAL;
			packet.Data[0] = SCMD3_GFX_OBJ_TEXTACOLOR;
			packet.Data[1] = 0; //id
#ifdef ENABLE_BG_VIDEO
			packet.Data[2] = 0xf0; //blue
			packet.Data[3] = 0x00;
#else
			packet.Data[2] = 0xff; //white
			packet.Data[3] = 0xff;
#endif
			packet.Length = 4;
			sendPacketLog(&packet, &ret, 1000);
			packetCount++;

			delay(20);
			quint64 etmin = 0xFFFFFFFF;
			quint64 etmax = 0;
			quint64 etavg = 0;
			int okCount = 0;
			for (int i = 0; i < TEST_LOOPS; i++)
			{
				//change font size
				packet.Command = PCMD2_GFX_PORTAL;
				packet.Data[0] = SCMD3_GFX_OBJ_FONTSIZE;
				packet.Data[1] = 0; //id
				packet.Data[2] = 10 + (i * 10); //size
				packet.Length = 3;
				sendPacketLog(&packet, &ret, 1000);
				packetCount++;

				//write text
				uint16_t x, y;
				quint64 etime = 0;
				x = 0;
				y = 100;
				packet.Command = PCMD3_TTFONT_PORTAL;
				packet.Data[0] = SCMD3_TTFONT_NEWTEXT;
				packet.Data[1] = i + 10; //id
				packet.Data[2] = 0; //options
				packet.Data[3] = x & 0xff; //x
				packet.Data[4] = (x >> 8) & 0xff; //x
				packet.Data[5] = y & 0xff; //y
				packet.Data[6] = (y >> 8) & 0xff; //y
				packet.Data[7] = 10; //z
				packet.Data[8] = 0; //touch
				packet.Length = 9;
				packet.Length += snprintf((char *)&packet.Data[9], sizeof(packet.Data) - 9, "t#st!ng");
				if (sendPacketLog(&packet, &ret, 20000, &etime))
				{
					//only successful draws are timed
					if (etime > etmax)
						etmax = etime;
					if (etime < etmin)
						etmin = etime;
					etavg += etime;
					okCount++;
				}
				packetCount++;

				delay(100);
			}
			if (okCount > 0)
				results.append(tr("%1;%L2;%L3;%L4;%5").arg(fontList[fontNum]).arg(etavg / (double)okCount)
						.arg(etmin).arg(etmax).arg(TEST_LOOPS - okCount));
			else
				results.append(tr("%1;;;;%2").arg(fontList[fontNum]).arg(TEST_LOOPS));
			logOutput(tr("PACKET COUNT: %1").arg(packetCount));
		}

		logOutput(tr("RESULTS CSV LOOPS=%1 ===================").arg(TEST_LOOPS), true);
		logOutput("font-name;avg;min;max;failed", true);
		for (int i = 0; i < results.count(); i++)
			logOutput(results.at(i), true);
		logOutput("===================", true);
		results.clear();
	}

	//cleanup
	packetInterface->close();
	delete packetInterface;
	//done
	end(true, tr("Finished."));
	return;
}

bool MainTest::sendPacketLog(Serpak_Packet_t *packet, Serpak_Packet_t *ret, int wait, quint64 *etime)
{
	quint64 elapsed = 0;
	cfPacket_Response_t r;
	r = packetInterface->sendAndWaitForReply(packet, ret, wait, &elapsed);
	switch (r)
	{
	case CFPKT_OK :
		logOutput(tr("OK      Cmd=%1 Elapsed=%L2").arg(packet->Command).arg(elapsed));
		if (etime != NULL)
			*etime = elapsed;
		break;
	default :
	case CFPKT_ERROR :
		logOutput(tr("ERROR   Cmd=%1 Elapsed=%L2").arg(packet->Command).arg(elapsed));
		break;
	case CFPKT_SEND_ERROR :
		logOutput(tr("SENDERR Cmd=%1 Elapsed=%L2").arg(packet->Command).arg(elapsed));
		break;
	case CFPKT_TIMEOUT :
		logOutput(tr("TIMEOUT Cmd=%1 Elapsed=%L2").arg(packet->Command).arg(elapsed));
		break;
	}
	return r == CFPKT_OK;
}

void MainTest::delay(int millisecondsToWait)
{
	QTime dieTime = QTime::currentTime().addMSecs(millisecondsToWait);
	while (QTime::currentTime() < dieTime)
		QCoreApplication::processEvents(QEventLoop::AllEvents, 100);
}

void MainTest::end(bool ok, QString msg)
{
	if (! msg.isEmpty())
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
		logOutput(tr("Incoming packet - %1 %2").arg(incoming.Command).arg(incoming.Length));
	(void)packetCount;
}
