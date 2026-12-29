#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>

#include "CFA039xx-N-V.h"

CFA039xxNV displayModule;

void setup()
{
  Wire.begin();
  displayModule.begin(Wire, 0x44, 9);



}




void loop()
{





}