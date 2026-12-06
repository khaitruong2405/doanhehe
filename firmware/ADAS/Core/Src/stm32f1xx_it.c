/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file    stm32f1xx_it.c
  * @brief   Interrupt Service Routines.
  ******************************************************************************
  * @attention
  *
  * <h2><center>&copy; Copyright (c) 2026 STMicroelectronics.
  * All rights reserved.</center></h2>
  *
  * This software component is licensed by ST under BSD 3-Clause license,
  * the "License"; You may not use this file except in compliance with the
  * License. You may obtain a copy of the License at:
  *                        opensource.org/licenses/BSD-3-Clause
  *
  ******************************************************************************
  */
/* USER CODE END Header */

/* Includes ------------------------------------------------------------------*/
#include "main.h"
#include "stm32f1xx_it.h"
#include <stdbool.h>
/* Private includes ----------------------------------------------------------*/
/* USER CODE BEGIN Includes */
/* USER CODE END Includes */

/* Private typedef -----------------------------------------------------------*/
/* USER CODE BEGIN TD */

/* USER CODE END TD */

/* Private define ------------------------------------------------------------*/
/* USER CODE BEGIN PD */

/* USER CODE END PD */

/* Private macro -------------------------------------------------------------*/
/* USER CODE BEGIN PM */

/* USER CODE END PM */

/* Private variables ---------------------------------------------------------*/
/* USER CODE BEGIN PV */

/* USER CODE END PV */

/* Private function prototypes -----------------------------------------------*/
/* USER CODE BEGIN PFP */

/* USER CODE END PFP */

/* Private user code ---------------------------------------------------------*/
/* USER CODE BEGIN 0 */

/* USER CODE END 0 */

/* External variables --------------------------------------------------------*/

/* USER CODE BEGIN EV */

/* USER CODE END EV */

/******************************************************************************/
/*           Cortex-M3 Processor Interruption and Exception Handlers          */
/******************************************************************************/
/**
  * @brief This function handles Non maskable interrupt.
  */
void NMI_Handler(void)
{
  /* USER CODE BEGIN NonMaskableInt_IRQn 0 */

  /* USER CODE END NonMaskableInt_IRQn 0 */
  /* USER CODE BEGIN NonMaskableInt_IRQn 1 */
  while (1)
  {
  }
  /* USER CODE END NonMaskableInt_IRQn 1 */
}

/**
  * @brief This function handles Hard fault interrupt.
  */
void HardFault_Handler(void)
{
  /* USER CODE BEGIN HardFault_IRQn 0 */

  /* USER CODE END HardFault_IRQn 0 */
  while (1)
  {
    /* USER CODE BEGIN W1_HardFault_IRQn 0 */
    /* USER CODE END W1_HardFault_IRQn 0 */
  }
}

/**
  * @brief This function handles Memory management fault.
  */
void MemManage_Handler(void)
{
  /* USER CODE BEGIN MemoryManagement_IRQn 0 */

  /* USER CODE END MemoryManagement_IRQn 0 */
  while (1)
  {
    /* USER CODE BEGIN W1_MemoryManagement_IRQn 0 */
    /* USER CODE END W1_MemoryManagement_IRQn 0 */
  }
}

/**
  * @brief This function handles Prefetch fault, memory access fault.
  */
void BusFault_Handler(void)
{
  /* USER CODE BEGIN BusFault_IRQn 0 */

  /* USER CODE END BusFault_IRQn 0 */
  while (1)
  {
    /* USER CODE BEGIN W1_BusFault_IRQn 0 */
    /* USER CODE END W1_BusFault_IRQn 0 */
  }
}

/**
  * @brief This function handles Undefined instruction or illegal state.
  */
void UsageFault_Handler(void)
{
  /* USER CODE BEGIN UsageFault_IRQn 0 */

  /* USER CODE END UsageFault_IRQn 0 */
  while (1)
  {
    /* USER CODE BEGIN W1_UsageFault_IRQn 0 */
    /* USER CODE END W1_UsageFault_IRQn 0 */
  }
}

/**
  * @brief This function handles System service call via SWI instruction.
  */
void SVC_Handler(void)
{
  /* USER CODE BEGIN SVCall_IRQn 0 */

  /* USER CODE END SVCall_IRQn 0 */
  /* USER CODE BEGIN SVCall_IRQn 1 */

  /* USER CODE END SVCall_IRQn 1 */
}

/**
  * @brief This function handles Debug monitor.
  */
void DebugMon_Handler(void)
{
  /* USER CODE BEGIN DebugMonitor_IRQn 0 */

  /* USER CODE END DebugMonitor_IRQn 0 */
  /* USER CODE BEGIN DebugMonitor_IRQn 1 */

  /* USER CODE END DebugMonitor_IRQn 1 */
}

/**
  * @brief This function handles Pendable request for system service.
  */
void PendSV_Handler(void)
{
  /* USER CODE BEGIN PendSV_IRQn 0 */

  /* USER CODE END PendSV_IRQn 0 */
  /* USER CODE BEGIN PendSV_IRQn 1 */

  /* USER CODE END PendSV_IRQn 1 */
}

/**
  * @brief This function handles System tick timer.
  */
void SysTick_Handler(void)
{
  /* USER CODE BEGIN SysTick_IRQn 0 */

  /* USER CODE END SysTick_IRQn 0 */
  HAL_IncTick();
  /* USER CODE BEGIN SysTick_IRQn 1 */

  /* USER CODE END SysTick_IRQn 1 */
}

/******************************************************************************/
/* STM32F1xx Peripheral Interrupt Handlers                                    */
/* Add here the Interrupt Handlers for the used peripherals.                  */
/* For the available peripheral interrupt handler names,                      */
/* please refer to the startup file (startup_stm32f1xx.s).                    */
/******************************************************************************/

/* USER CODE BEGIN 1 */
#include <string.h>
#include "motor_control.h"
#include "uart_link.h"

extern volatile char turn_signal_state;
extern volatile char last_rx_char;
extern volatile uint32_t last_rx_time;
extern volatile uint32_t rx_char_count;

#define TURN_LEFT_PIN       GPIO_PIN_8
#define TURN_RIGHT_PIN      GPIO_PIN_9

volatile uint32_t uart2_rx_bytes = 0;
volatile uint32_t uart2_rx_errors = 0;
volatile uint32_t uart2_rx_lines = 0;
char uart2_last_line[48];

static char u2_rx_buf[48];
static uint8_t u2_rx_idx = 0, u2_discard = 0;



/**
  * @brief Ngat nhan UART2 - Ket noi voi Man hinh cam ung ESP32-2432 CYD (PA2 TX / PA3 RX @ 115200)
  */

/* A single request carries all four feature bits. F103 owns AEB actuation. */
static volatile uint8_t confirmed_feature_mask;

static bool cfg4_hex(const char *p, unsigned length, uint32_t *out)
{
    uint32_t value = 0;
    for (unsigned i = 0; i < length; ++i) {
        unsigned ch = (unsigned char)p[i];
        if (ch >= '0' && ch <= '9') ch -= '0';
        else if (ch >= 'A' && ch <= 'F') ch = ch - 'A' + 10U;
        else return false;
        value = (value << 4) | ch;
    }
    *out = value;
    return true;
}

static bool apply_cfg4(const char *line)
{
    if (strlen(line) != 15 || strncmp(line, "CFG4:", 5) || line[13] != ':')
        return false;
    uint32_t nonce, mask;
    if (!cfg4_hex(line+5, 8, &nonce) || !cfg4_hex(line+14, 1, &mask))
        return false;
    (void)nonce;
    if (!Motor_OnLine((mask & 2U) ? "AEB:ON" : "AEB:OFF")) return false;
    confirmed_feature_mask = (uint8_t)mask;
    char ack[20] = "ACK:";
    memcpy(ack+4, line, 15);
    ack[18] = "0123456789ABCDEF"[confirmed_feature_mask];
    UartLink_SendLine(USART2, ack);
    return true;
}

void USART2_IRQHandler(void)
{
    uint32_t sr = USART2->SR;
    if (sr & (USART_SR_ORE | USART_SR_NE | USART_SR_FE | USART_SR_PE)) { uart2_rx_errors++; u2_discard=1; u2_rx_idx=0; }

    if (sr & (USART_SR_RXNE | USART_SR_ORE | USART_SR_NE | USART_SR_FE | USART_SR_PE)) {
        char c = (char)(USART2->DR & 0xFF);
        if (sr & USART_SR_RXNE) {
            rx_char_count++;
            uart2_rx_bytes++;
            last_rx_time = HAL_GetTick();
            last_rx_char = c;

            if (c == '\n' || c == '\r') {
                if (u2_discard) { u2_discard=0; u2_rx_idx=0; return; }
                if (u2_rx_idx > 0) {
                    u2_rx_buf[u2_rx_idx] = '\0';
                    memcpy(uart2_last_line, u2_rx_buf, u2_rx_idx + 1U);
                    uart2_rx_lines++;

                    /* Dong bo trang thai xi-nhan (neu khong bi ADAS can thiep) */
                    if (!adas_active) {
                        if (strcmp(u2_rx_buf, "L") == 0 || strcmp(u2_rx_buf, "l") == 0) {
                            turn_signal_state = 'L';
                        } else if (strcmp(u2_rx_buf, "R") == 0 || strcmp(u2_rx_buf, "r") == 0) {
                            turn_signal_state = 'R';
                        } else if (strcmp(u2_rx_buf, "H") == 0 || strcmp(u2_rx_buf, "h") == 0) {
                            turn_signal_state = 'H';
                        } else if (strcmp(u2_rx_buf, "O") == 0 || strcmp(u2_rx_buf, "o") == 0) {
                            turn_signal_state = 'O';
                        }
                    }

                    /* Xu ly lenh toc do dong co (V:xx hoac M:xx,xx hoac STOP) */
                    if (strcmp(u2_rx_buf, "PING:CYD") == 0) UartLink_SendLine(USART2, "ACK:F103");
                    if (!apply_cfg4(u2_rx_buf)) Motor_OnLine(u2_rx_buf);
                    /* F103_AEB_PWM_22_12 */
                    if (strcmp(u2_rx_buf, "AEB:ON") == 0) {
                        UartLink_SendLine(USART2, "ACK:AEB:ON");
                    } else if (strcmp(u2_rx_buf, "AEB:OFF") == 0) {
                        UartLink_SendLine(USART2, "ACK:AEB:OFF");
                    }

                    u2_rx_idx = 0;
                }
            } else if (u2_discard) {
                /* Ignore entire damaged frame, never parse its tail as a command. */
            } else if (u2_rx_idx < sizeof(u2_rx_buf) - 1) {
                u2_rx_buf[u2_rx_idx++] = c;
            } else {
                u2_discard=1; u2_rx_idx = 0;
            }
        }
    }
    UartLink_TxIRQ(USART2);
}
/* USER CODE END 1 */
/************************ (C) COPYRIGHT STMicroelectronics *****END OF FILE****/

/* ECHO1 PA8, ECHO2 PB11, ECHO3 PB7. */
void EXTI9_5_IRQHandler(void)
{
    HAL_GPIO_EXTI_IRQHandler(GPIO_PIN_7);
    HAL_GPIO_EXTI_IRQHandler(GPIO_PIN_8);
}
void EXTI15_10_IRQHandler(void)
{
    HAL_GPIO_EXTI_IRQHandler(GPIO_PIN_11);
}
/* ADAS_FEATURE_SYNC_V1 */
