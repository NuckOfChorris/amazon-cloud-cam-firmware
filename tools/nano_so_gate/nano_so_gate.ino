// nano_so_gate: hold the camera's flash data-out line (SO) low for one
// bootloader status read, timed from the console text.
//
// Arduino Nano (ATmega328P, 16 MHz). See docs/bootloader-source.md, "The
// protected length in the kernel command line is sampled once, early".
//
// What it does: listens to the camera console (115200 8N1, 3.3 V), waits for
// the text "idme_init", pulls SO low at once, and lets go when "Net:" arrives
// or after 250 ms, whichever is first. By then the bootloader has read the
// flash status register as zero and told Linux nothing is write-protected.
//
// Wiring
//   Nano GND  -> camera ground (pad 2A)
//   Nano D7   -> camera console transmit (pad 5B) through 10k in series.
//                D7 is the analog comparator input, so the 3.3 V signal is
//                judged against 1.1 V, not against the Nano's 5 V thresholds.
//   Nano D4   -> 1k -> base of an NPN (2N2222, BC547, 2N3904)
//                10k from base to emitter, emitter to ground,
//                collector to the SO wire (U703 pin 2).
//                With an N-channel logic MOSFET (2N7000, BS170): D4 to gate,
//                10k gate to source, source to ground, drain to the SO wire.
//   Nano USB  -> PC (commands and report, 115200)
//
// With the transistor an unpowered or resetting Nano leaves SO alone and 5 V
// never reaches the flash line. USE_TRANSISTOR 0 drives SO directly from
// D4+D5 tied together, as an open drain (the pins only ever sink). In that
// mode the Nano MUST be powered before the camera, or its protection diodes
// load the line and the camera will not boot.
//
// Commands (one character over USB serial)
//   d  dry run: watch one boot and report, without touching SO
//   a  armed: do it for real on the next boot
//   h  hold SO low for 6 s (fastboot only, to test the pull with a probe)
//   any key during d or a cancels

#include <Arduino.h>
#include <string.h>

#define USE_TRANSISTOR 1

// 16 MHz / 113636 baud (the camera's real rate: 40 MHz / 16 / 22) = 140.8
static const uint16_t BIT_TICKS = 141;
static const uint32_t TICKS_PER_MS = 16000UL;
static const uint32_t HOLD_MAX_TICKS = 250UL * TICKS_PER_MS;    // failsafe release
static const uint32_t POST_TICKS = 30UL * TICKS_PER_MS;         // keep logging after release
static const uint32_t WAIT_MAX_TICKS = 180000UL * TICKS_PER_MS; // give up after 3 min

#if USE_TRANSISTOR
static inline void pullOn() { PORTD |= _BV(PD4); PORTB |= _BV(PB5); }
static inline void pullOff() { PORTD &= ~_BV(PD4); PORTB &= ~_BV(PB5); }
static void pullInit() { PORTD &= ~_BV(PD4); DDRD |= _BV(PD4); }
#else
// PORT bits stay 0 for ever: switching the direction register makes the pins
// sink or float, and they can never drive 5 V onto the flash line.
static const uint8_t OD_MASK = _BV(PD4) | _BV(PD5);
static inline void pullOn() { DDRD |= OD_MASK; PORTB |= _BV(PB5); }
static inline void pullOff() { DDRD &= ~OD_MASK; PORTB &= ~_BV(PB5); }
static void pullInit() { DDRD &= ~OD_MASK; PORTD &= ~OD_MASK; }
#endif

// Comparator output is 1 while the console line is below the 1.1 V reference.
static inline uint8_t lineLow() { return ACSR & _BV(ACO); }

static uint16_t ovf;
// Timer1 runs at 16 MHz and wraps every 4.096 ms. Interrupts are off while
// listening, so the overflow flag is polled here. Call at least every 4 ms.
static inline uint32_t nowTicks() {
  uint16_t t = TCNT1;
  if (TIFR1 & _BV(TOV1)) {
    TIFR1 = _BV(TOV1);
    ovf++;
    t = TCNT1;
  }
  return ((uint32_t)ovf << 16) | t;
}

// Plain constants, not an enum: the Arduino IDE hoists function prototypes above type definitions.
static const uint8_t FIRED = 0, NOT_SEEN = 1, ABORTED = 2;

static uint8_t pre[64];
static uint8_t preIdx;
static uint8_t post[200];
static uint8_t postLen;
static uint32_t nBytes, tTrig, tEnd;
static uint8_t endReason; // 1 = saw "Net:", 2 = failsafe time-out

static uint8_t capture(bool live) {
  static const char PAT[] = "idme_init";
  static const char END[] = "Net:";
  const uint8_t PATLEN = sizeof(PAT) - 1, ENDLEN = sizeof(END) - 1;
  uint8_t pi = 0, ei = 0;
  bool triggered = false, holding = false;
  uint8_t res = NOT_SEEN;

  preIdx = 0;
  postLen = 0;
  nBytes = 0;
  tTrig = tEnd = 0;
  endReason = 0;
  memset(pre, 0, sizeof(pre));
  Serial.flush();
  while (Serial.available()) Serial.read();

  noInterrupts();
  ovf = 0;
  TCNT1 = 0;
  TIFR1 = _BV(TOV1) | _BV(ICF1);

  for (;;) {
    // Idle. The comparator feeds Timer1 input capture, so the start-bit edge
    // is time-stamped in hardware and this loop only has to notice it within
    // about one bit time.
    for (;;) {
      if (TIFR1 & _BV(ICF1)) break;
      uint32_t n = nowTicks();
      if (TIFR1 & _BV(ICF1)) break;
      if (holding && n - tTrig >= HOLD_MAX_TICKS) {
        pullOff();
        holding = false;
        tEnd = n;
        endReason = 2;
      }
      if (TIFR1 & _BV(ICF1)) break;
      if (triggered && !holding && n - tEnd >= POST_TICKS) {
        res = FIRED;
        goto done;
      }
      if (!triggered && n >= WAIT_MAX_TICKS) goto done;
      if (UCSR0A & _BV(RXC0)) {
        res = ABORTED;
        goto done;
      }
    }

    // Sample the eight data bits at their centres, measured from the edge.
    uint16_t t = ICR1 + BIT_TICKS + BIT_TICKS / 2;
    uint8_t b = 0;
    for (uint8_t i = 0; i < 8; i++) {
      while ((int16_t)(TCNT1 - t) < 0) {}
      b >>= 1;
      if (!lineLow()) b |= 0x80;
      t += BIT_TICKS;
    }
    // From here the next falling edge can only be the next start bit.
    TIFR1 = _BV(ICF1);
    uint32_t n = nowTicks();
    nBytes++;

    if (!triggered) {
      pre[preIdx++ & 63] = b;
      if (b == (uint8_t)PAT[pi]) pi++;
      else pi = (b == (uint8_t)PAT[0]) ? 1 : 0;
      if (pi == PATLEN) {
        if (live) pullOn();
        triggered = holding = true;
        tTrig = n;
      }
    } else {
      if (postLen < sizeof(post)) post[postLen++] = b;
      if (holding) {
        if (b == (uint8_t)END[ei]) ei++;
        else ei = (b == (uint8_t)END[0]) ? 1 : 0;
        if (ei == ENDLEN) {
          pullOff();
          holding = false;
          tEnd = n;
          endReason = 1;
        }
      }
    }
  }

done:
  pullOff();
  interrupts();
  return res;
}

static void printText(const uint8_t *p, uint8_t len) {
  for (uint8_t i = 0; i < len; i++) {
    uint8_t c = p[i];
    if (c == '\n') Serial.print(F(" / "));
    else if (c >= 32 && c < 127) Serial.write(c);
    else if (c != '\r' && c != 0) Serial.write('.');
  }
  Serial.println();
}

static void report(bool live, uint8_t res) {
  Serial.println();
  Serial.print(F("mode: "));
  Serial.println(live ? F("ARMED") : F("dry run"));
  Serial.print(F("console bytes decoded: "));
  Serial.println(nBytes);
  if (res == ABORTED) Serial.println(F("result: cancelled from the PC"));
  if (res == NOT_SEEN) Serial.println(F("result: trigger text not seen in 3 minutes"));
  if (res == FIRED) {
    Serial.print(F("result: "));
    Serial.println(live ? F("SO was pulled low") : F("would have pulled SO low"));
    Serial.print(F("hold time, us: "));
    Serial.println((tEnd - tTrig) / 16);
    Serial.print(F("released by: "));
    Serial.println(endReason == 1 ? F("Net: seen") : F("250 ms failsafe"));
  }
  // Rotate the ring so the text reads in order.
  uint8_t tmp[64];
  for (uint8_t i = 0; i < 64; i++) tmp[i] = pre[(preIdx + i) & 63];
  Serial.print(F("before trigger: "));
  printText(tmp, 64);
  Serial.print(F("after trigger:  "));
  printText(post, postLen);
  Serial.println(F("ready: d = dry run, a = armed, h = hold 6 s"));
}

void setup() {
  pullInit();
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, LOW);
  pinMode(7, INPUT);

  // Comparator: internal 1.1 V reference on the + input, D7 (AIN1) on the -
  // input, output routed to Timer1 input capture.
  ADCSRB &= ~_BV(ACME);
  DIDR1 |= _BV(AIN1D);
  ACSR = _BV(ACBG) | _BV(ACIC);
  // Timer1: free running at 16 MHz, capture on the comparator output rising
  // (console line falling), noise canceller on.
  TCCR1A = 0;
  TCCR1B = _BV(ICNC1) | _BV(ICES1) | _BV(CS10);

  Serial.begin(115200);
  delay(5); // reference settles in well under a millisecond
  Serial.println(F("nano_so_gate ready: d = dry run, a = armed, h = hold 6 s"));
}

void loop() {
  if (!Serial.available()) return;
  char c = Serial.read();
  if (c == 'd' || c == 'a') {
    bool live = (c == 'a');
    Serial.println(live ? F("ARMED: power-cycle the camera now")
                        : F("dry run: power-cycle the camera now"));
    uint8_t r = capture(live);
    report(live, r);
  } else if (c == 'h') {
    Serial.println(F("holding SO low for 6 s"));
    pullOn();
    delay(6000);
    pullOff();
    Serial.println(F("released"));
  } else if (c == 'p') {
    // PC-timed pulse: the PC watches the console on its own serial adapter
    // and sends this the moment it sees the trigger text. Used when D7 must
    // stay off pad 5B (connecting it there made the camera boot with a
    // silent console, 24 Nov 2026).
    pullOn();
    Serial.write('P'); // goes out as the pull starts, so the PC can time it
    delay(150);
    pullOff();
    Serial.println(F(" pulled for 150 ms, released"));
  } else if (c == 'e') {
    Serial.write('E'); // echo only, for measuring the PC round trip
  } else if (c == 'l') {
    // Where is the console line sitting? Idle UART is high (3.3 V); a pin
    // that is not being driven sits on the camera's 10k pull-down.
    uint16_t lows = 0;
    for (uint16_t i = 0; i < 1000; i++) {
      if (lineLow()) lows++;
      delayMicroseconds(100);
    }
    Serial.print(F("console line below 1.1 V in "));
    Serial.print(lows);
    Serial.println(F(" of 1000 samples"));
  } else if (c > ' ') {
    Serial.println(F("d = dry run, a = armed, h = hold 6 s"));
  }
}
