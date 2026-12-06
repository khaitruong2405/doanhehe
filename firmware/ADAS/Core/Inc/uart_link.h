#ifndef UART_LINK_H
#define UART_LINK_H
#include "stm32f1xx_hal.h"
/* Enqueue complete packets; only the TXE ISR writes USART DR. */
uint8_t UartLink_Send(USART_TypeDef *port, const char *text);
uint8_t UartLink_SendLine(USART_TypeDef *port, const char *line);
void UartLink_TxIRQ(USART_TypeDef *port);
extern volatile uint32_t uart2_tx_bytes;
extern volatile uint32_t uart2_tx_dropped;
#endif
