#include <stdint.h>
#include <stdlib.h>
#include "fifo.h"

FIFO_t *FIFO_Init(FIFO_COUNTER_TYPE Size)
{
	FIFO_t *New = (FIFO_t*)malloc(sizeof(FIFO_t));
	New->Buffer = (uint8_t*)malloc(Size);
	New->Length = Size;
	New->Head = 0;
	New->Tail = 0;
	return New;
}

void FIFO_Release(FIFO_t *FIFO)
{
	free((void*)FIFO->Buffer);
	free(FIFO);
}

FIFO_COUNTER_TYPE FIFO_Count(FIFO_t const *FIFO)
{
	return FIFO->Head - FIFO->Tail;
}

static bool FIFO_Full(FIFO_t const *FIFO)
{
	return (bool)(FIFO_Count(FIFO) == FIFO->Length);
}

static bool FIFO_Empty(FIFO_t const *FIFO)
{
	return (bool)(FIFO_Count(FIFO) == 0);
}

bool FIFO_Push(FIFO_t *FIFO, uint8_t Data)
{
	if (FIFO_Full(FIFO))
		return false;

	FIFO->Buffer[FIFO->Head % FIFO->Length] = Data;
	FIFO->Head++;
	return true;
}

bool FIFO_Pop(FIFO_t *FIFO, uint8_t *Data)
{
	if (FIFO_Empty(FIFO))
		return false;

	*Data = FIFO->Buffer[FIFO->Tail % FIFO->Length];
	FIFO->Tail++;
	return true;
}

bool FIFO_Peek(FIFO_t *FIFO, FIFO_COUNTER_TYPE Position, uint8_t *Data)
{
	if (FIFO_Empty(FIFO))
		return false;

	*Data = FIFO->Buffer[(FIFO->Tail + Position) % FIFO->Length];
	return true;
}
