#ifndef FIFO_H_
#define FIFO_H_

#include <stdint.h>

//FIFO_COUNTER_TYPE must handle values 2x the size
//of the largest FIFO buffer

#define FIFO_COUNTER_TYPE   uint32_t

typedef struct
{
	volatile FIFO_COUNTER_TYPE		Head;		// next write position
	volatile FIFO_COUNTER_TYPE		Tail;		// next read position
	volatile uint8_t                *Buffer;	// block of memory or array of data
	FIFO_COUNTER_TYPE				Length;     // size of the buffer
} FIFO_t;

FIFO_t *FIFO_Init(FIFO_COUNTER_TYPE Size);
void FIFO_Release(FIFO_t *FIFO);
bool FIFO_Push(FIFO_t *FIFO, uint8_t Data);
bool FIFO_Pop(FIFO_t *FIFO, uint8_t *Data);
bool FIFO_Peek(FIFO_t *FIFO, FIFO_COUNTER_TYPE Position, uint8_t *Data);
FIFO_COUNTER_TYPE FIFO_Count(FIFO_t const *FIFO);

#endif
