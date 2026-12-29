/* ===========================================================================

 Crystalfontz CFA039xx-N-V module I2C / SPI communications example.
 This example is designed to run on a Seeeduino v4.2 development board.
 It should also run on an Arduino Uno with minimal (or no) changes.

 This example may also work with other Crystalfontz Intelligent packet based
 displays that use an I2C / SPI interface, but it has not been tested as yet.

 Mark Williams (2024)
 Distributed under the "The Unlicense".
 http://unlicense.org
 This is free and unencumbered software released into the public domain.
 For more details, see the website above.

=========================================================================== */

#include <Arduino.h>
#include "fifo.h"
#include "cfa_commands.h"

//////////////////////////////////////////////////////////////////////////////////////////////////////

//PROJECT SETTINGS

// Misc standalone settings
#define STANDALONE_LOOP_DELAY     100   /*=4 updates/sec*/
#define STANDALONE_EXTENDED_INFO        /*show extra packet count info on display*/

//interface selection (select one)
//#define IFACE_SERIAL
//#define IFACE_I2C
#define IFACE_SPI

//SERIAL Interface connections
// SEEEDUINO <-> CFA039xx-N-V
// 

//I2C Interface connections
// SEEEDUNIO <-> CFA039xx-N-V
// SCL <-> H1-P4
// SDA <-> H1-P3
// PIN9 <-> H1-P13 (data ready)
// GND <-> H1-P15 (ground)

//SPI Interface connections
// SEEEDUNIO <-> CFA039xx-N-V
// MOSI/PIN11 <-> H1-P8
// MISO/PIN12 <-> H1-P7
// SCK/PIN13 <-> H1-P10
// PIN10 <-> H1-P9 (slave select)
// PIN9 <-> H1-P12 (data ready)
// GND <-> H1-P15 (ground)

//////////////////////////////////////////////////////////////////////////////////////////////////////

#ifdef IFACE_SERIAL
# error NOT YET IMPLEMENTED :(
// Not yet implemented due to Arduino Uno / Seeeduino only hvaing one Serial
// port which is used for host PC USB coms
#endif

#ifndef IFACE_I2C
# ifndef IFACE_SPI
#  ifndef IFACE_SERIAL
#    error YOU MUST SELECT A MODULE INTERFACE ABOVE
#  endif
# endif
#endif

//////////////////////////////////////////////////////////////////////////////////////////////////////

//interface settings
#ifdef IFACE_I2C
#include <Wire.h>
# define IFACE_I2C_ADDR		  0x44
# define IFACE_I2C_SPEED	  100000
# define IFACE_I2C_READY	  9
# define IFACE_I2C_REQ_LEN	4
#endif
#ifdef IFACE_SPI
# include <SPI.h>
# define IFACE_SPI_SPEED	  1000000UL
# define IFACE_SPI_BITFIRST	MSBFIRST
# define IFACE_SPI_MODE		  SPI_MODE0
# define IFACE_SPI_SS		    10
# define IFACE_SPI_READY  	9
# define IFACE_SPI_REQ_LEN	16
#endif

#define IFACE_READY_WAIT	50 /*mS*/

//////////////////////////////////////////////////////////////////////////////////////////////////////

//maximum CFA039xx total packet length is 128 bytes, but we set a lower number here
//so we dont use up all the Arduino/Seeduino's RAM.
//this will need to be set higher if you do expect to send/recv packets larger than
//the 64 bytes set here.
#define PACKET_MAX_DATA_LENGTH	64

//make sure we can buffer up a few packets worth of data.
//this must be PACKET_MAX_DATA_LENGTH*2 in size at a minimum, so
//getPacketFromFIFO() can deal with any garbage data
//also, the smaller the buffer, the more often you need to call getPacketFromFIFO() to make sure
//the incoming FIFO buffer does not overflow.
#define FIFO_IN_LENGTH			(PACKET_MAX_DATA_LENGTH*4)

typedef union
{
	uint8_t		b[2];
	uint16_t	w;
} wordUnion_t;

typedef struct
{
	uint8_t		command;
	uint8_t		length;
	uint8_t		data[PACKET_MAX_DATA_LENGTH];
	wordUnion_t	CRC;
} CFAPacket_t;

//this macro will only work with hosts (like the Arduino) that are little-endian
#define CFPKT_SET_16BIT_VALUE(varbase,value)  *(uint16_t*)&(varbase)=((value)&0xFFFF)

//////////////////////////////////////////////////////////////////////////////////////////////////////

FIFO_DATA_TYPE moduleInFIFOBuffer[FIFO_IN_LENGTH];
FIFO_t moduleInFIFO;

uint16_t recieveData(uint16_t readyWaitmS);
bool sendPacket(CFAPacket_t *packet);
bool getPacketFromFIFO(FIFO_t *FIFO, CFAPacket_t *packet);
uint16_t getCRC(uint8_t *data, uint8_t length);
void debugPrintPacket(const char *append, CFAPacket_t *packet);

#ifdef IFACE_SPI
SPISettings spiSettings = SPISettings(IFACE_SPI_SPEED, IFACE_SPI_BITFIRST, IFACE_SPI_MODE);
#endif

//////////////////////////////////////////////////////////////////////////////////////////////////////

//use a global var for this, as multiples in each function (where needed)
//are overflowing the stack
CFAPacket_t outPacket;

//rainbow RGB values + white and black
#define RAINBOW_COLORS  9
const uint8_t rainbow[RAINBOW_COLORS][3] =
{
  {0, 0, 0},      // Black
  {255, 0, 0},    // Red
  {255, 127, 0},  // Orange
  {255, 255, 0},  // Yellow
  {0, 255, 0},    // Green
  {0, 0, 255},    // Blue
  {75, 0, 130},   // Indigo
  {148, 0, 211},  // Violet
  {255, 255, 255} // White
};

//////////////////////////////////////////////////////////////////////////////////////////////////////

void setup()
{
	//run at power-on/reset of the Seeeduino/Arduino
	//setup interfaces / variables
	
	//debug out
	Serial.begin(115200);
	Serial.write("\n\nsetup()\n");

	//packet fifo init
	FIFO_Init(&moduleInFIFO, moduleInFIFOBuffer, FIFO_IN_LENGTH);

	//cfa module interface init
#ifdef IFACE_I2C
	Wire.begin();
	pinMode(IFACE_I2C_READY, INPUT_PULLUP); //I2C-Ready
#endif
#ifdef IFACE_SPI
	pinMode(IFACE_SPI_SS, OUTPUT); //SPI-SS
	digitalWrite(IFACE_SPI_SS, HIGH); //SS deselect
#ifdef IFACE_SPI_READY
	pinMode(IFACE_SPI_READY, INPUT_PULLUP); //SPI-Ready

#endif  
	SPI.begin();
#endif
}

void loop(void)
{
  //main arduino api/framework loop
	CFAPacket_t inPacket;

  //setup the initial display
  Serial.write("inital display setup\n");

  //clear the screen
  outPacket.command = PCMD2_CLEAR_LCD;
  outPacket.length = 0;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //set the display backlight brightness to 100%
  outPacket.command = PCMD2_LCD_AND_KEYPAD_BACKLIGHT;
  outPacket.data[0] = 100; //set the new backlight brightness
  outPacket.length = 1;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet
 
  //set the display background to bright white
  outPacket.command = PCMD3_GFX_PORTAL;
  outPacket.data[0] = SCMD3_GFX_BACKGROUNDCOLOR;
  CFPKT_SET_16BIT_VALUE(outPacket.data[1], 0xFFFF); //RGB565 color value
  outPacket.length = 3;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //display the crystalfontz startup image
  //this is just so we have something to display as a background, since we may not have
  //any other images available on on-board flash / microsd
  outPacket.command = PCMD3_IMAGE_PORTAL;
  outPacket.data[0] = SCMD3_IMAGE_LOAD;
  outPacket.data[1] = 1; //new gfx object ID number
  outPacket.data[2] = 0; //option flags (none set)
  CFPKT_SET_16BIT_VALUE(outPacket.data[3], 0); //X display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[5], 0); //Y display coord
  outPacket.data[7] = 1; //image z-index (gfx objects drawn in order of low to high values)
  outPacket.data[8] = 0; //no touch screen reporting
  //set image file name to "CFBOOTLOGO"
  //we use strcpy_P and the F() macro here to load the filename string directly
  //from Arduino flash into the outPacket struct
  strcpy_P(&outPacket.data[9], (const char *)PSTR("CFBOOTLOGO")); 
  outPacket.length = 9 + 10;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet
  delay(250); //give it a moment to load the image

  //place a filled semi-opaque sketch layer over the top to dim the background & image
  //first set style fill-color a to dark yellow
  outPacket.command = PCMD3_GFX_PORTAL;
  outPacket.data[0] = SCMD3_GFX_OBJ_FILLACOLOR;
  outPacket.data[1] = 0; //gfx object id of 0 sets the style default 
  CFPKT_SET_16BIT_VALUE(outPacket.data[2], 0x42C0); //RGB565 color (yellow'ish)
  outPacket.length = 4;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //next set the style new object opacity to 70% (value of 180)
  outPacket.command = PCMD3_GFX_PORTAL;
  outPacket.data[0] = SCMD3_GFX_OBJ_OPACITY;
  outPacket.data[1] = 0; //gfx object id of 0 sets the style default 
  outPacket.data[2] = 180; //opacity value (0 to 255)
  outPacket.length = 3;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //now create the sketch gfx object, make it cover the full screen, filled with
  //black (from style fill-a color), at a higher z-index than the CFBOOTLOGO image to cover
  //it, using the defult opacity set in the last command
  outPacket.command = PCMD3_SKETCH_PORTAL;
  outPacket.data[0] = SCMD3_SKETCH_NEW;
  outPacket.data[1] = 2; //new gfx object ID number
  outPacket.data[2] = 1; //option flags (1 = fill with style fill-a color)
  CFPKT_SET_16BIT_VALUE(outPacket.data[3], 0); //X display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[5], 0); //Y display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[7], 480); //width
  CFPKT_SET_16BIT_VALUE(outPacket.data[9], 128); //height
  outPacket.data[11] = 2; //z-index of 2
  outPacket.data[12] = 0; //no touch screen reporting
  outPacket.length = 13;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //set the fill-a default color and opacity back to defauls for the following
  //object creation
  //fill-a color (RGB565 0x3812)
  outPacket.command = PCMD3_GFX_PORTAL;
  outPacket.data[0] = SCMD3_GFX_OBJ_FILLACOLOR;
  outPacket.data[1] = 0; //gfx object id of 0 sets the style default 
  CFPKT_SET_16BIT_VALUE(outPacket.data[2], 0x3812); //RGB565 color
  outPacket.length = 4;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet
  //set default opacity (value of 255)
  outPacket.command = PCMD3_GFX_PORTAL;
  outPacket.data[0] = SCMD3_GFX_OBJ_OPACITY;
  outPacket.data[1] = 0; //gfx object id of 0 sets the style default 
  outPacket.data[2] = 255; //opacity value
  outPacket.length = 3;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //we can fit in three rows of 32 pixel high controls with 8 pixel spaces
  //between each

  //create a number-edit control to change backlight brightness
  outPacket.command = PCMD3_NUMEDIT_PORTAL;
  outPacket.data[0] = SCMD3_NUMEDIT_NEW;
  outPacket.data[1] = 10; //new gfx object ID number
  outPacket.data[2] = (1<<5); //options flags (set bit5=state change report packets)
  CFPKT_SET_16BIT_VALUE(outPacket.data[3], 10); //X display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[5], 8); //Y display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[7], 220); //width
  CFPKT_SET_16BIT_VALUE(outPacket.data[9], 32); //height
  outPacket.data[11] = 10; //z-index of 10
  outPacket.data[12] = 0; //touch reporting off (option flags set state reporting)
  CFPKT_SET_16BIT_VALUE(outPacket.data[13], 1); //min value (we dont want to turn off the display completely)
  CFPKT_SET_16BIT_VALUE(outPacket.data[15], 100); //max value
  CFPKT_SET_16BIT_VALUE(outPacket.data[17], 100); //starting value
  strcpy_P(&outPacket.data[19], (const char *)PSTR("LCD Bright")); //set label
  outPacket.length = 19 + 10;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //create a slide bar to change indicator leds
  outPacket.command = PCMD3_SLIDER_PORTAL;
  outPacket.data[0] = SCMD3_SLIDER_NEW;
  outPacket.data[1] = 11; //new gfx object ID number
  outPacket.data[2] = (1<<2) | (1<<5); //options flags (set bit2=value on right, bit5=state change report packets)
  CFPKT_SET_16BIT_VALUE(outPacket.data[3], 240); //X display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[5], 8); //Y display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[7], 230); //width
  CFPKT_SET_16BIT_VALUE(outPacket.data[9], 32); //height
  outPacket.data[11] = 10; //z-index of 10
  outPacket.data[12] = 0; //touch reporting off (option flags set state reporting)
  CFPKT_SET_16BIT_VALUE(outPacket.data[13], 0); //min value
  CFPKT_SET_16BIT_VALUE(outPacket.data[15], RAINBOW_COLORS * 8); //max value
  CFPKT_SET_16BIT_VALUE(outPacket.data[17], 0); //starting value
  strcpy_P(&outPacket.data[19], (const char *)PSTR("Ind LED")); //set label
  outPacket.length = 19 + 7;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //create a toggle push button which will cycle through
  //keypad button colors when enabled
  outPacket.command = PCMD3_CHECKBOX_PORTAL;
  outPacket.data[0] = SCMD3_CHECKBOX_NEW;
  outPacket.data[1] = 12; //new gfx object ID number
  outPacket.data[2] = (1<<3) | (1<<6); //options flags (set bit3=check box, bit6=state change report packets)
  CFPKT_SET_16BIT_VALUE(outPacket.data[3], 10); //X display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[5], 48); //Y display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[7], 180); //width
  CFPKT_SET_16BIT_VALUE(outPacket.data[9], 32); //height
  outPacket.data[11] = 10; //z-index of 10
  outPacket.data[12] = 0; //touch reporting off (option flags set state reporting)
  outPacket.data[13] = 0; //starting state (unchecked)
  strcpy_P(&outPacket.data[14], (const char *)PSTR("KP LED Cycle")); //set label
  outPacket.length = 13 + 13;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //create a progress bar to show keypad led cycle
  outPacket.command = PCMD3_PROGRESSBAR_PORTAL;
  outPacket.data[0] = SCMD3_PROGRESSBAR_NEW;
  outPacket.data[1] = 13; //new gfx object ID number
  outPacket.data[2] = 0; //options flags (none)
  CFPKT_SET_16BIT_VALUE(outPacket.data[3], 200); //X display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[5], 48); //Y display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[7], 270); //width
  CFPKT_SET_16BIT_VALUE(outPacket.data[9], 32); //height
  outPacket.data[11] = 10; //z-index of 10
  outPacket.data[12] = 0; //touch reporting off (option flags set state reporting)
  CFPKT_SET_16BIT_VALUE(outPacket.data[13], 0); //min value
  CFPKT_SET_16BIT_VALUE(outPacket.data[15], RAINBOW_COLORS * 8); //max value
  CFPKT_SET_16BIT_VALUE(outPacket.data[17], 0); //starting value
  outPacket.length = 19;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //create toggle button to switch to touch position test
  outPacket.command = PCMD3_BUTTON_PORTAL;
  outPacket.data[0] = SCMD3_BUTTON_NEW;
  outPacket.data[1] = 14; //new gfx object ID number
  outPacket.data[2] = (1<<1) | (1<<4); //options flags (set bit1=toggle button, bit4=state change report packets)
  CFPKT_SET_16BIT_VALUE(outPacket.data[3], 160); //X display coord (center this one)
  CFPKT_SET_16BIT_VALUE(outPacket.data[5], 88); //Y display coord
  CFPKT_SET_16BIT_VALUE(outPacket.data[7], 160); //width
  CFPKT_SET_16BIT_VALUE(outPacket.data[9], 32); //height
  outPacket.data[11] = 10; //z-index of 10
  outPacket.data[12] = 0; //touch reporting off (option flags set state reporting)
  strcpy_P(&outPacket.data[13], (const char *)PSTR("Color Toggle")); //set text label
  outPacket.length = 13 + 12;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //do first LED updates
  KeypadLEDCycle();
  IndLEDUpdate(0);

  //finished setting up the display, sit in a main loop and wait for report packets
  bool keypadCycleEnabled = false;
  while(1)
  {
    //check for inpcoming report packets
    //buffer up data from the module
    recieveData(IFACE_READY_WAIT);
    //sift through raw data for valid packets
		while (getPacketFromFIFO(&moduleInFIFO, &inPacket))
		{
			//got a packet, log it
			debugPrintPacket("IN", &inPacket);
      //check the incoming packet for a gfx object control value update
      //data[0] is the gfx object ID of the control
      if ((inPacket.command == PRPT_NUMEDIT) && (inPacket.data[0] == 10))
      {
        //this a lcd brightness numedit control report packet
        //update the display backlight brightness to the new level
        outPacket.command = PCMD2_LCD_AND_KEYPAD_BACKLIGHT;
        outPacket.data[0] = inPacket.data[1]; //set the new backlight brightness
        outPacket.length = 1;
        sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet
      }
      else if ((inPacket.command == PRPT_SLIDER) && (inPacket.data[0] == 11))
      {
        //this is a indication led slider control value update
        IndLEDUpdate(inPacket.data[1]); //pass low byte of value to function
      }
      else if ((inPacket.command == PRPT_CHECKBOX) && (inPacket.data[0] == 12))
      {
        //this is a keypad LED cycle checkbox control value update
        keypadCycleEnabled = (inPacket.data[1] & 1) ? true : false;
      }      
      else if ((inPacket.command == PRPT_BUTTON) && (inPacket.data[0] == 14))
      {
        //toggle background overlay color
        uint16_t fillColor;
        if (inPacket.data[1] == 0)
          //button status is up, use original yellow color
          fillColor = 0x42C0;
        else
          //button state is depressed, use a purple color
          fillColor = 0x8010;
        
        //set the color by filling the sketch object we created earlier with 
        //a filled rectangle of the above color
        //the original opacity of the sketch objetc is maintained, so the
        //background image is still visible through it
        outPacket.command = PCMD3_SKETCH_PORTAL;
        outPacket.data[0] = SCMD3_SKETCH_RECT;
        outPacket.data[1] = 2; //existing gfx object ID number
        outPacket.data[2] = 1; //option flags (1 = fill with color)
        CFPKT_SET_16BIT_VALUE(outPacket.data[3], 0); //X display coord
        CFPKT_SET_16BIT_VALUE(outPacket.data[5], 0); //Y display coord
        CFPKT_SET_16BIT_VALUE(outPacket.data[7], 479); //width
        CFPKT_SET_16BIT_VALUE(outPacket.data[9], 127); //height
        outPacket.data[11] = 0; //rect corner radius (0=no rounded corner)
        CFPKT_SET_16BIT_VALUE(outPacket.data[12], fillColor); //fill color
        CFPKT_SET_16BIT_VALUE(outPacket.data[14], fillColor); //border color (not used here)
        outPacket.length = 16;
        sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet
      }      
		}

    //do keypad led cycle if enabled
    if (keypadCycleEnabled == true)
    {
      KeypadLEDCycle();
    }

    //loop delay
    delay(STANDALONE_LOOP_DELAY);
  }
}

//////////////////////////////////////////////////////////////////////////////////////////////////////
//////////////////////////////////////////////////////////////////////////////////////////////////////

void KeypadSetKey(uint8_t key, uint8_t R, uint8_t G, uint8_t B)
{
  outPacket.command = PCMD2_LCD_AND_KEYPAD_BACKLIGHT;
  outPacket.data[0] = 0; //bitmap of indicator leds to change (none)
  outPacket.data[1] = (1<<key); //bitmap of keypad leds to change
  outPacket.data[2] = R; //red value
  outPacket.data[3] = G; //green value
  outPacket.data[4] = B; //blue value
  outPacket.length = 5;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet
}

void RainbowGetRGB(uint8_t lastColor, uint8_t step, uint8_t *R, uint8_t *G, uint8_t *B)
{
  //step is 0 to 7
  //lastColor is 0 to RAINBOW_COLORS
  //calc last and next colors

  //limit/wrap lastColor
  lastColor = lastColor % RAINBOW_COLORS;
  
  //get next color & limit/wrap
  uint8_t nextColor = (lastColor + 1) % RAINBOW_COLORS;

  //calc RGB fade values
  *R = rainbow[lastColor][0] + ( (rainbow[nextColor][0] - rainbow[lastColor][0]) * step / 8 );
  *G = rainbow[lastColor][1] + ( (rainbow[nextColor][1] - rainbow[lastColor][1]) * step / 8 );
  *B = rainbow[lastColor][2] + ( (rainbow[nextColor][2] - rainbow[lastColor][2]) * step / 8 );
}

void KeypadLEDCycle(void)
{
  //this function fades the keypad LEDs through the colors of the rainbow
  uint8_t R,G,B;
  uint8_t color;
  static uint8_t keypadLEDStepCount = 0;

  //we'll do 8 steps between each color in the table to fade
  keypadLEDStepCount++;
  if (keypadLEDStepCount >= RAINBOW_COLORS * 8)
    keypadLEDStepCount = 0;
  
  //update progress bar with step count
  outPacket.command = PCMD3_PROGRESSBAR_PORTAL;
  outPacket.data[0] = SCMD3_PROGRESSBAR_VALUE;
  outPacket.data[1] = 13; //exisiting progress bar gfx object ID number
  outPacket.data[2] = keypadLEDStepCount; //lower value byte
  outPacket.data[3] = 0; //higher value byte
  outPacket.length = 4;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet
  
  //set up key color
  color = (keypadLEDStepCount >> 3) + 0;
  RainbowGetRGB(color, keypadLEDStepCount % 8, &R,&G,&B);
  KeypadSetKey(0, R, G, B);

  //set enter key color
  color = (keypadLEDStepCount >> 3) + 2;
  if (color > RAINBOW_COLORS-1) color = color - RAINBOW_COLORS;
  RainbowGetRGB(color, keypadLEDStepCount % 8, &R,&G,&B);
  KeypadSetKey(1, R, G, B);

  //also set progress bar color here to the same
  //color as the enter key
  outPacket.command = PCMD3_GFX_PORTAL;
  outPacket.data[0] = SCMD3_GFX_OBJ_CONTROLACOLOR;
  outPacket.data[1] = 13; //exisiting progress bar gfx object ID number
  CFPKT_SET_16BIT_VALUE(outPacket.data[2],
    ((R & 0b11111000) << 8) | ((G & 0b11111100) << 3) | (B >> 3)); //the color in RGB565
  outPacket.length = 4;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet

  //set cancel key color  
  color = (keypadLEDStepCount >> 3) + 4;
  if (color > RAINBOW_COLORS-1) color = color - RAINBOW_COLORS;
  RainbowGetRGB(color, keypadLEDStepCount % 8, &R,&G,&B);
  KeypadSetKey(2, R, G, B);
  
  //set left key color
  color = (keypadLEDStepCount >> 3) + 6;
  if (color > RAINBOW_COLORS-1) color = color - RAINBOW_COLORS;
  RainbowGetRGB(color, keypadLEDStepCount % 8, &R,&G,&B);
  KeypadSetKey(3, R, G, B);
  
  //set right key color
  color = (keypadLEDStepCount >> 3) + 8;
  if (color > RAINBOW_COLORS-1) color = color - RAINBOW_COLORS;
  RainbowGetRGB(color, keypadLEDStepCount % 8, &R,&G,&B);
  KeypadSetKey(4, R, G, B);
  
  //set down key color
  color = (keypadLEDStepCount >> 3) + 5;
  if (color > RAINBOW_COLORS-1) color = color - RAINBOW_COLORS;
  RainbowGetRGB(color, keypadLEDStepCount % 8, &R,&G,&B);
  KeypadSetKey(5, R, G, B);
}

void IndSetLED(uint8_t ledIndex, uint8_t R, uint8_t G, uint8_t B)
{
  outPacket.command = PCMD2_LCD_AND_KEYPAD_BACKLIGHT;
  outPacket.data[0] = (1<<ledIndex); //bitmap of indicator leds to change (none)
  outPacket.data[1] = 0; //bitmap of keypad leds to change
  outPacket.data[2] = R; //red value
  outPacket.data[3] = G; //green value
  outPacket.data[4] = B; //blue value
  outPacket.length = 5;
  sendPacket(&outPacket); //send the packet, dont wait for a reply/ack packet
}

void IndLEDUpdate(uint8_t value)
{
  //this function updates the indicator LEDs colors depending on the passed value
  //we use the rainbow colors, with 8 steps per color
  uint8_t R,G,B;
  uint8_t color;
  //led 0 (top)
  color = (value >> 3) + 0;
  RainbowGetRGB(color, value % 8, &R,&G,&B);
  IndSetLED(0, R, G, B);
  //led 1
  color = (value >> 3) + 2;
  RainbowGetRGB(color, value % 8, &R,&G,&B);
  IndSetLED(1, R, G, B);
  //led 2
  color = (value >> 3) + 5;
  RainbowGetRGB(color, value % 8, &R,&G,&B);
  IndSetLED(2, R, G, B);
  //led 3 (bottom)
  color = (value >> 3) + 8;
  RainbowGetRGB(color, value % 8, &R,&G,&B);
  IndSetLED(3, R, G, B);
}

//////////////////////////////////////////////////////////////////////////////////////////////////////

void debugPrintPacket(const char *prepend, CFAPacket_t *packet)
{
	//write debug packet info to host
	uint8_t i, p = 0;

  if (prepend != NULL)
    Serial.print(prepend);

  Serial.print(F(" c:")); Serial.print(packet->command);
  Serial.print(F(" l:")); Serial.print(packet->length);
  Serial.print(F(" d:"));
	for (i = 0; i < packet->length; i++)
  {
    Serial.print(packet->data[i], DEC);
    Serial.print(F(","));
  }
  Serial.print(F("\n"));
  Serial.flush();
}

bool sendPacket(CFAPacket_t *packet)
{
	//send a packet
	uint8_t		i, remaining, sent;
	//calc CRC
	packet->CRC.w = getCRC((byte*)packet, 2+packet->length);
	//
	debugPrintPacket("OUT", packet);
	//send the packet
#ifdef IFACE_I2C
	//put the packet to send into a data buffer, and send it
	uint8_t outbuf[packet->length+4];
	uint8_t c = 0;
	outbuf[c++] = packet->command;
	outbuf[c++] = packet->length;
	for (i = 0; i < packet->length; i++)
		outbuf[c++] = packet->data[i];
	outbuf[c++] = packet->CRC.b[0];
	outbuf[c++] = packet->CRC.b[1];
  //arduino wire lib cant send more than 32 bytes at a time
  //so send in 32 byte chunks first
  remaining = packet->length+4;
  sent = 0;
  while (remaining > 32)
  {
    Wire.beginTransmission(IFACE_I2C_ADDR);
    Wire.write(&outbuf[sent], 32);
    Wire.endTransmission();
    sent += 32;
    remaining -= 32;
  }
  //now send whats left
  if (remaining > 0)
  {
    Wire.beginTransmission(IFACE_I2C_ADDR);
    Wire.write(&outbuf[sent], remaining);
    Wire.endTransmission();
  }
    
  /*
  //should work, but isnt reliable with some versions
  //of the arduino api
  Wire.setWireTimeout(1000000, true); //1000mS timeout
  Wire.write(outbuf, packet->length+4);
  if (Wire.getWireTimeoutFlag())
    Serial.write("data write timeout\n");
  else
    Serial.write("data sent\n");
  */

#endif
#ifdef IFACE_SPI
	//any time we write SPI data, we also buffer up incoming data
	//getPacketFromFIFO() takes care of removing any trash bytes
	//between packets
	SPI.beginTransaction(spiSettings);
	digitalWrite(IFACE_SPI_SS, LOW); //slave-select
	FIFO_Push(&moduleInFIFO, SPI.transfer(packet->command));
	FIFO_Push(&moduleInFIFO, SPI.transfer(packet->length));
	for (i = 0; i < packet->length; i++)
		FIFO_Push(&moduleInFIFO, SPI.transfer(packet->data[i]));
	FIFO_Push(&moduleInFIFO, SPI.transfer(packet->CRC.b[0]));
	FIFO_Push(&moduleInFIFO, SPI.transfer(packet->CRC.b[1]));
	digitalWrite(IFACE_SPI_SS, HIGH); //slave-deselect
	SPI.endTransaction();
#endif
	return true;
}

#ifdef IFACE_I2C
uint16_t recieveData(uint16_t readyWaitmS)
{
	//checks interface for incoming data
	//if any present, puts on moduleInFIFO
	uint16_t count = 0;

	//request data from the I2C slave (the CFA module)
	//since we dont know how much data is in the CFA modules outgoing buffer,
	//read 8 bytes at a time until the data ready line goes high
	unsigned long timeout;

	//wait for ready pin to go low indicating data is ready to read
	//to exit immediatley if ready is not low, use recieveData(0)
	timeout = millis() + readyWaitmS;
	while (digitalRead(IFACE_I2C_READY) == HIGH)
	{
		if (millis() > timeout)
			//wait timeout
			return 0;
	}

	//while the ready pin is low, there is data to read, get it
	Wire.setWireTimeout(1000000, true); //1000mS timeout
  while(digitalRead(IFACE_I2C_READY) == LOW)
	{
		//req I2C data
		Wire.requestFrom(IFACE_I2C_ADDR, IFACE_I2C_REQ_LEN);
		while(Wire.available())
		{
			//put it in the incoming fifo
			if (!FIFO_Push(&moduleInFIFO, Wire.read()))
				//returns false if FIFO is full
				//stop reading
				break;
			//count it for ret
			count++;
		}
	}
	//return data read qty
	return count;
}
#endif

#ifdef IFACE_SPI
uint16_t recieveData(uint16_t readyWaitmS)
{
	//checks interface for incoming data
	//if any present, puts on moduleInFIFO
	uint16_t count = 0;

	//request data from the SPI slave (the CFA module)
	//since we dont know how much data is in the CFA modules outgoing buffer,
	//read 8 bytes at a time until the data ready line goes high
	uint8_t data;
	unsigned long timeout;

	//wait for ready pin to go low indicating data is ready to read
	//to exit immediatley if ready is not low, use recieveData(0)
#ifdef IFACE_SPI_READY  

	timeout = millis() + readyWaitmS;
	while (digitalRead(IFACE_SPI_READY) == HIGH)
	{
		if (millis() > timeout)
			//wait timeout
			return 0;
	}
	SPI.beginTransaction(spiSettings);
	digitalWrite(IFACE_SPI_SS, LOW); //slave-select
	while (digitalRead(IFACE_SPI_READY) == LOW)
	{
		//ready data while the ready pin remains low
		//to get data we need to send data, so just send 0xFF's
		data = SPI.transfer(0xFF);
		//put it in our incoming buffer. getPacketFromFIFO() takes care of
		//removing any trash bytes between packets
		if (!FIFO_Push(&moduleInFIFO, data))
			//returns false if FIFO is full
			//stop reading
			break;
		//loop again, try to get more data
		count++;
	}
	//done
	digitalWrite(IFACE_SPI_SS, HIGH); //slave-deselect
	SPI.endTransaction();
  
#else
  
  //no IFACE_SPI_READY used
	SPI.beginTransaction(spiSettings);
	digitalWrite(IFACE_SPI_SS, LOW); //slave-select
  uint8_t datarep_count = 0;
  uint8_t last_data = 0;
  while (datarep_count < 3)
  {
    //read data, send 0xFF's
		//to get data we need to send data, so just send 0xFF's
		data = SPI.transfer(0xFF);
		//put it in our incoming buffer. getPacketFromFIFO() takes care of
		//removing any trash bytes between packets
		if (!FIFO_Push(&moduleInFIFO, data))
			//returns false if FIFO is full
			//stop reading
			break;
    //check for data repetition
    //we have no way of knowing when the module has no more data to
    //send, so we'll stop when the last byte has been repeated three times
    datarep_count++;
    if (last_data != data)
    {
      datarep_count = 0;
      last_data = data;
    }
    count++;
  }
  //done
	digitalWrite(IFACE_SPI_SS, HIGH); //slave-deselect
	SPI.endTransaction();
#endif

	//return data read qty
	return count;
}
#endif

bool getPacketFromFIFO(FIFO_t *FIFO, CFAPacket_t *packet)
{
	//return first packet found on input FIFO
	FIFO_LENGTH_TYPE	positionCount;
	FIFO_LENGTH_TYPE	inQueue;
	FIFO_LENGTH_TYPE	i;
  uint8_t           DataBuf;

	//check for enough data in fifo
	inQueue = FIFO_Count(FIFO);
	if (inQueue < PACKET_HEADER_SIZE)
		//needs to have 4 or more bytes to contain valid packet
		return false;

	//check for packets
	for (positionCount = 0; positionCount < inQueue - (PACKET_HEADER_SIZE-1); positionCount++)
	{
		FIFO_Peek(FIFO, positionCount, &packet->command);
		FIFO_Peek(FIFO, positionCount + 1, &packet->length);
		//check Command/reply/report
		if (
				(packet->command & (PCMD_REPLY | PCMD_REPORT | PCMD_ERROR)) && //replies only
				(packet->length < PACKET_CFA039_DATA_SIZE+1) &&
				(inQueue > (positionCount + packet->length + PACKET_HEADER_SIZE - 1))
				)
		{
			//valid length, check CRC
			for (i = 0; i < packet->length; i++)
				FIFO_Peek(FIFO, positionCount + 2 + i, &packet->data[i]);
			FIFO_Peek(FIFO, positionCount + 2 + packet->length + 0, &packet->CRC.b[0]);
			FIFO_Peek(FIFO, positionCount + 2 + packet->length + 1, &packet->CRC.b[1]);
			if (getCRC((byte*)packet, 2+packet->length) == packet->CRC.w)
			{
				//valid CRC, is a packet (packet ready to be returned)
				//remove packet (and data before it) from the queue
        for (i = 0; i < (positionCount + packet->length + PACKET_HEADER_SIZE); i++)
          FIFO_Pop(FIFO, &DataBuf);
				//done
				return true;
			}
		}
	}

	//no packet found, pop off bad bytes (fifo-tail -> (fifo-head - PACKET_MAX_DATA_LEN))
	if (inQueue > PACKET_MAX_SIZE(PACKET_CFA039_DATA_SIZE))
	{
		//quick adjust FIFO length
    for (i = 0; i < packet->length + PACKET_HEADER_SIZE; i++)
      FIFO_Pop(FIFO, &DataBuf);
	}

	//done
	return false;
}

//////////////////////////////////////////////////////////////////////////////////////////////////////

//CRC lookup table to avoid bit-shifting loops
//fast, but uses some extra program space
const uint16_t CRCLookupTable[256] =
	{0x00000,0x01189,0x02312,0x0329B,0x04624,0x057AD,0x06536,0x074BF,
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
	0x07BC7,0x06A4E,0x058D5,0x0495C,0x03DE3,0x02C6A,0x01EF1,0x00F78};

uint16_t getCRC(uint8_t *data, uint8_t length)
{
	register uint16_t newCrc = 0xFFFF;
  //calculate the crc
	while (length--)
		newCrc = (newCrc >> 8) ^ CRCLookupTable[(newCrc ^ *data++) & 0xff];
	//make this crc match the one's complement that is sent in the packet
	return (~newCrc);
}
