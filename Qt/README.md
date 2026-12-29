# CFA039xx Qt Examples

Command line Qt examples that talk to a Crystalfontz CFA039xx-N-V module (CFA039A0-N-V or CFA039B0-N-V) over its serial port.

| Example | What it does |
| --- | --- |
| `FontBenchmark` | Draws text in 10 fonts at 24 sizes and reports how long the module takes to reply to each draw command. |
| `ImageSend` | Sends a 32x32 ARGB8888 image of random pixels from the host to the module. |

Each example is self-contained. `cfpacketinterface.*`, `fifo.*` and `packet_commands.h` are the same in both, and can be reused in your own project.

## Requirements

- Qt with the SerialPort module (Debian: `sudo apt install qt6-serialport-dev`). Built with Qt 6.4.2.
- A C++17 compiler.

## Build

```
cd FontBenchmark
qmake6
make
```

Use the same steps for `ImageSend`.

## Run

Pass the module's serial port as the only argument. The port is opened at 115200 baud.

```
./CFA039xx_FontBenchmark /dev/ttyXXX
./CFA039xx_ImageSend /dev/ttyXXX
```

Both exit with 1 if the arguments are wrong or the port can't be opened. `ImageSend` also exits with 1 if the image can't be sent or the module returns an error.

## FontBenchmark notes

The first font tested is built in to the module. The others are loaded from `b:\fonts` on the microSD card, so copy the font files listed in `fontList` (`main_test.cpp`) there first. The fonts are not included. A font that fails to load is reported and skipped.

Options are set by the defines at the top of `main_test.cpp`.

Results are printed at the end, separated by semicolons:

| Column | Meaning |
| --- | --- |
| `font-name` | Font file, or `inbuilt` |
| `avg`, `min`, `max` | Time from sending the draw command to receiving the reply, in microseconds |
| `failed` | Number of draws that failed, or `load failed` |
