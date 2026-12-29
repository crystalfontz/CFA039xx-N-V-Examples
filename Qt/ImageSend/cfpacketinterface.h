#ifndef CFPACKETINTERFACE_H
#define CFPACKETINTERFACE_H

#include <QObject>
#include <stdint.h>
#include <QSerialPort>
#include <QQueue>
#include "fifo.h"
#include "packet_commands.h"

////////////////////////////////////////////////////

//coms structs
typedef union
{
	uint8_t		b[2];
	uint16_t		w;
} uint16_u;

typedef struct
{
	uint8_t		Command;
	uint8_t		Length;
	uint8_t		Data[PACKET_MAX_DATA_SIZE];
	uint16_u		PacketCRC;
} Serpak_Packet_t;

typedef enum
{
	CFPKT_OK = 0,
	CFPKT_SEND_ERROR,
	CFPKT_ERROR,
	CFPKT_TIMEOUT
} cfPacket_Response_t;

////////////////////////////////////////////////////

class cfPacketInterface : public QObject
{
	Q_OBJECT
public:
	explicit cfPacketInterface(QObject *parent = nullptr,
		QString serialPortName = "", int baudRate = 115200);
	~cfPacketInterface();

	bool open(QString serialPortName = "", int baudRate = 0);
	void close(void);

	bool readPacket(Serpak_Packet_t *packet);
	bool sendPacket(Serpak_Packet_t *Packet);
	bool sendRawData(unsigned char *Data, int Length);
	bool waitForSent(int waitTime=1000);
	cfPacket_Response_t sendAndWaitForReply(Serpak_Packet_t *outPacket, Serpak_Packet_t *returnPacket=NULL, int waitTime=1000, quint64 *elapsedMicroSec=NULL);

signals:
	void readyRead(quint64 packetCount);

private:
	QString		serialPortName;
	int			baudRate;
	bool		blockReadyRead;

	QSerialPort				*serialPort;
	FIFO_t					*incomingData;
	QQueue<Serpak_Packet_t>	*incomingPackets;

	bool getPacket(FIFO_t *FIFO, Serpak_Packet_t *Packet);
	uint16_t getCRC(uint8_t *data, uint16_t length);

public slots:
	void onSerialDataReady(void);
};

#endif // CFPACKETINTERFACE_H
