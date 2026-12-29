#include "cfpacketinterface.h"
#include <string.h>
#include <QElapsedTimer>
#include <QCoreApplication>

//fifo.h is used for the incoming data stream, as QByteArray is less efficient and has no peek

cfPacketInterface::cfPacketInterface(QObject *parent, QString serialPortName, int baudRate)
	: QObject{parent}
{
	//locals
	this->serialPortName = serialPortName;
	this->baudRate = baudRate;
	serialPort = NULL;
	incomingData = NULL;
	incomingPackets = NULL;
	blockReadyRead = false;
}

cfPacketInterface::~cfPacketInterface(void)
{
	close();
}

bool cfPacketInterface::open(QString serialPortName, int baudRate)
{
	//locals
	if (serialPortName != "")
		this->serialPortName = serialPortName;
	if (baudRate != 0)
		this->baudRate = baudRate;

	//setup the serial port
	serialPort = new QSerialPort(this);
	serialPort->setPortName(this->serialPortName);
	serialPort->setBaudRate(this->baudRate);
	serialPort->setDataBits(QSerialPort::Data8);
	serialPort->setParity(QSerialPort::NoParity);
	serialPort->setStopBits(QSerialPort::OneStop);
	serialPort->setFlowControl(QSerialPort::NoFlowControl);
	//open the serial port
	serialPort->open(QIODevice::ReadWrite);
	//check
	if (serialPort->isOpen() != true)
	{
		//failed
		return false;
	}
	serialPort->clear();

	//setup incoming raw data FIFO
	incomingData = FIFO_Init(1024*1024);
	if (incomingData == NULL)
	{
		//failed
		return false;
	}

	//setup incoming packet queue
	incomingPackets = new QQueue<Serpak_Packet_t>;

	//go serial
	connect(serialPort, SIGNAL(readyRead()), this, SLOT(onSerialDataReady()));

	return true;
}

void cfPacketInterface::close(void)
{
	if (serialPort != NULL)
	{
		serialPort->close();
		delete serialPort;
		serialPort = NULL;
	}
	if (incomingPackets != NULL)
	{
		delete incomingPackets;
		incomingPackets = NULL;
	}
	if (incomingData != NULL)
	{
		FIFO_Release(incomingData);
		incomingData = NULL;
	}
}

///////////////////////////////////////////////////////////

void cfPacketInterface::onSerialDataReady(void)
{
	//incoming data slot

	//buffer up incoming data
	uint8_t data;
	while (serialPort->read((char*)&data, 1) == 1)
		FIFO_Push(incomingData, data);

	//check for incoming packets
	Serpak_Packet_t incoming;
	while (getPacket(incomingData, &incoming))
	{
		//we have a packet
		//add it to the queue
		if (incomingPackets != NULL)
			incomingPackets->enqueue(incoming);
	}
	if ((incomingPackets != NULL) && (incomingPackets->count() > 0) && (blockReadyRead != true))
		emit readyRead(incomingPackets->count());
}

bool cfPacketInterface::readPacket(Serpak_Packet_t *packet)
{
	if (incomingPackets != NULL)
	{
		if (incomingPackets->isEmpty())
			return false;
		*packet = incomingPackets->dequeue();
		return true;
	}
	return false;
}

///////////////////////////////////////////////////////////

bool cfPacketInterface::getPacket(FIFO_t *FIFO, Serpak_Packet_t *Packet)
{
	//return first packet found on input buffer
	FIFO_COUNTER_TYPE	PositionCount;
	FIFO_COUNTER_TYPE	InQueue;
	FIFO_COUNTER_TYPE	i;
	uint8_t		d;

	//search for valid packets
	InQueue = FIFO_Count(FIFO);

	if (InQueue >= PACKET_HEADER_SIZE) //min packet length
	{
		for (PositionCount = 0; PositionCount < InQueue - 3; PositionCount++)
		{
			FIFO_Peek(FIFO, PositionCount, &Packet->Command);
			FIFO_Peek(FIFO, PositionCount + 1, &Packet->Length);

			//check Command/reply/report
			if (
				(Packet->Length < PACKET_MAX_DATA_SIZE + 1) &&
				(InQueue >= (PositionCount + Packet->Length + PACKET_HEADER_SIZE)))
			{
				//valid length, check CRC
				for (i = 0; i < Packet->Length; i++)
					FIFO_Peek(FIFO, PositionCount + 2 + i, &Packet->Data[i]);

				FIFO_Peek(FIFO, PositionCount + 2 + Packet->Length + 0, &Packet->PacketCRC.b[0]);
				FIFO_Peek(FIFO, PositionCount + 2 + Packet->Length + 1, &Packet->PacketCRC.b[1]);

				if (getCRC((uint8_t*)Packet, 2+Packet->Length) == Packet->PacketCRC.w)
				{
					//valid CRC, is a packet (packet already to be returned)
					//remove packet (and data before it) from the queue
					for (i = 0; i < PositionCount + 2 + Packet->Length + 2; i++)
						FIFO_Pop(FIFO, &d);
					//done
					return true;
				}
			}
		}
	}

	//no packet found, pop off bad bytes (fifo-tail -> (fifo-head - PACKET_MAX_SIZE))
	if (InQueue > PACKET_MAX_SIZE(PACKET_MAX_DATA_SIZE))
	{
		for (i = 0; i < InQueue - PACKET_MAX_SIZE(PACKET_MAX_DATA_SIZE); i++)
			FIFO_Pop(FIFO, &d);
	}

	//done
	return false;
}

bool cfPacketInterface::sendPacket(Serpak_Packet_t *Packet)
{
	uint8_t OutBuffer[PACKET_MAX_SIZE(PACKET_MAX_DATA_SIZE)];

	if (Packet->Length > PACKET_MAX_DATA_SIZE)
		Packet->Length = PACKET_MAX_DATA_SIZE;

	Packet->PacketCRC.w = getCRC((uint8_t*)Packet, Packet->Length + 2);

	OutBuffer[0] = Packet->Command;
	OutBuffer[1] = Packet->Length;
	memcpy(OutBuffer + 2, Packet->Data, Packet->Length);
	OutBuffer[2+Packet->Length+0] = Packet->PacketCRC.b[0];
	OutBuffer[2+Packet->Length+1] = Packet->PacketCRC.b[1];

	int len = Packet->Length + 4;
	if (serialPort->write((char*)OutBuffer, len) != len)
		return false;
	return true;
}

bool cfPacketInterface::sendRawData(unsigned char *Data, int Length)
{
	return serialPort->write((char*)Data, Length) == Length;
}

bool cfPacketInterface::waitForSent(int waitTime)
{
	//wait until all queued outgoing data has been written to the port
	QElapsedTimer timer;

	timer.start();
	while (serialPort->bytesToWrite() > 0)
	{
		if (timer.elapsed() > waitTime)
			return false;
		QCoreApplication::processEvents(QEventLoop::AllEvents, 10);
	}
	return true;
}

cfPacket_Response_t cfPacketInterface::sendAndWaitForReply(Serpak_Packet_t *outPacket, Serpak_Packet_t *returnPacket, int waitTime, quint64 *elapsedMicroSec)
{
	Serpak_Packet_t tempP;
	Serpak_Packet_t *retPacket;
	QElapsedTimer timer;

	if (returnPacket == NULL)
		retPacket = &tempP;
	else
		retPacket = returnPacket;

	//block signal
	blockReadyRead = true;

	//send
	timer.start();
	if (sendPacket(outPacket) != true)
	{
		blockReadyRead = false;
		return CFPKT_SEND_ERROR;
	}
	QCoreApplication::processEvents(QEventLoop::AllEvents, 0);

	//wait for a reply
	int inQueue;
	uint8_t reqCommand = outPacket->Command;
	while(1)
	{
		//check events
		QCoreApplication::processEvents(QEventLoop::AllEvents, 0);
		//check packets for a reply with a matching command
		inQueue = incomingPackets->count();
		for (int i = 0; i < inQueue; i++)
		{
			*retPacket = incomingPackets->at(i);
			if ((retPacket->Command & 0xC0) == PCMD_REPORT)
				continue; //report IDs overlap command IDs, leave for readPacket()
			if ((retPacket->Command & 0x3F) == reqCommand)
			{
				//matched, remove it from the queue
				if (elapsedMicroSec != NULL)
					*elapsedMicroSec = timer.nsecsElapsed() / 1000;
				incomingPackets->removeAt(i);
				blockReadyRead = false;
				if ((retPacket->Command & 0xC0) == PCMD_REPLY)
					return CFPKT_OK;
				return CFPKT_ERROR;
			}
		}
		//timeout?
		if (timer.elapsed() > waitTime)
			break;
	}

	if (elapsedMicroSec != NULL)
		*elapsedMicroSec = timer.nsecsElapsed() / 1000;
	blockReadyRead = false;
	return CFPKT_TIMEOUT;
}

//////////////////////////////////////////////////////////////////////

//private globals
static const uint16_t CRCTable[] =
{
	0x00000,0x01189,0x02312,0x0329B,0x04624,0x057AD,0x06536,0x074BF,
	0x08C48,0x09DC1,0x0AF5A,0x0BED3,0x0CA6C,0x0DBE5,0x0E97E,0x0F8F7,
	0x01081,0x00108,0x03393,0x0221A,0x056A5,0x0472C,0x075B7,0x0643E,
	0x09CC9,0x08D40,0x0BFDB,0x0AE52,0x0DAED,0x0CB64,0x0F9FF,0x0E876,
	0x02102,0x0308B,0x00210,0x01399,0x06726,0x076AF,0x04434,0x055BD,
	0x0AD4A,0x0BCC3,0x08E58,0x09FD1,0x0EB6E,0x0FAE7,0x0C87C,0x0D9F5,
	0x03183,0x0200A,0x01291,0x00318,0x077A7,0x0662E,0x054B5,0x0453C,
	0x0BDCB,0x0AC42,0x09ED9,0x08F50,0x0FBEF,0x0EA66,0x0D8FD,0x0C974,
	0x04204,0x0538D,0x06116,0x0709F,0x00420,0x015A9,0x02732,0x036BB,
	0x0CE4C,0x0DFC5,0x0ED5E,0x0FCD7,0x08868,0x099E1,0x0AB7A,0x0BAF3,
	0x05285,0x0430C,0x07197,0x0601E,0x014A1,0x00528,0x037B3,0x0263A,
	0x0DECD,0x0CF44,0x0FDDF,0x0EC56,0x098E9,0x08960,0x0BBFB,0x0AA72,
	0x06306,0x0728F,0x04014,0x0519D,0x02522,0x034AB,0x00630,0x017B9,
	0x0EF4E,0x0FEC7,0x0CC5C,0x0DDD5,0x0A96A,0x0B8E3,0x08A78,0x09BF1,
	0x07387,0x0620E,0x05095,0x0411C,0x035A3,0x0242A,0x016B1,0x00738,
	0x0FFCF,0x0EE46,0x0DCDD,0x0CD54,0x0B9EB,0x0A862,0x09AF9,0x08B70,
	0x08408,0x09581,0x0A71A,0x0B693,0x0C22C,0x0D3A5,0x0E13E,0x0F0B7,
	0x00840,0x019C9,0x02B52,0x03ADB,0x04E64,0x05FED,0x06D76,0x07CFF,
	0x09489,0x08500,0x0B79B,0x0A612,0x0D2AD,0x0C324,0x0F1BF,0x0E036,
	0x018C1,0x00948,0x03BD3,0x02A5A,0x05EE5,0x04F6C,0x07DF7,0x06C7E,
	0x0A50A,0x0B483,0x08618,0x09791,0x0E32E,0x0F2A7,0x0C03C,0x0D1B5,
	0x02942,0x038CB,0x00A50,0x01BD9,0x06F66,0x07EEF,0x04C74,0x05DFD,
	0x0B58B,0x0A402,0x09699,0x08710,0x0F3AF,0x0E226,0x0D0BD,0x0C134,
	0x039C3,0x0284A,0x01AD1,0x00B58,0x07FE7,0x06E6E,0x05CF5,0x04D7C,
	0x0C60C,0x0D785,0x0E51E,0x0F497,0x08028,0x091A1,0x0A33A,0x0B2B3,
	0x04A44,0x05BCD,0x06956,0x078DF,0x00C60,0x01DE9,0x02F72,0x03EFB,
	0x0D68D,0x0C704,0x0F59F,0x0E416,0x090A9,0x08120,0x0B3BB,0x0A232,
	0x05AC5,0x04B4C,0x079D7,0x0685E,0x01CE1,0x00D68,0x03FF3,0x02E7A,
	0x0E70E,0x0F687,0x0C41C,0x0D595,0x0A12A,0x0B0A3,0x08238,0x093B1,
	0x06B46,0x07ACF,0x04854,0x059DD,0x02D62,0x03CEB,0x00E70,0x01FF9,
	0x0F78F,0x0E606,0x0D49D,0x0C514,0x0B1AB,0x0A022,0x092B9,0x08330,
	0x07BC7,0x06A4E,0x058D5,0x0495C,0x03DE3,0x02C6A,0x01EF1,0x00F78
};

uint16_t cfPacketInterface::getCRC(uint8_t *data, uint16_t length)
{
	//CRC lookup table to avoid bit-shifting loops.
	uint16_t new_crc = 0xFFFF;
	//
	while(length--)
		new_crc = (new_crc >> 8) ^ CRCTable[(new_crc ^ *data++) & 0xFF];
	//Make this crc match the one's complement that is sent in the packet.
	return ~new_crc;
}
