// Board configuration. UNTESTED ON HARDWARE.
// Every value marked VERIFY must be checked against the MYOSA motherboard documentation
// (https://myosa-sensors.org/products/myosa-motherboard) before first power-up.
#pragma once
#define LUMENEST_I2C_SDA        21   // VERIFY: default ESP32 DevKit SDA
#define LUMENEST_I2C_SCL        22   // VERIFY: default ESP32 DevKit SCL
#define LUMENEST_I2C_CLOCK_HZ   100000
#define LUMENEST_APDS9960_ADDR  0x39 // fixed by the chip
#define LUMENEST_MPU6050_ADDR   0x68 // 0x69 if AD0 is high - VERIFY on the MYOSA board
#define LUMENEST_SI7021_ADDR    0x40 // fixed by the chip
#define LUMENEST_OLED_ADDR      0x3C // VERIFY (0x3D on some modules)
#define LUMENEST_GPIO_BUZZER_PIN 25  // VERIFY: free GPIO for the fallback buzzer
#define LUMENEST_BUZZER_ACTIVE_HIGH 1
