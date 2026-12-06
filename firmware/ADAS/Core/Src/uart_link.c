#include "uart_link.h"
#include <string.h>
#define TX_SIZE 512U
#define TX_MASK (TX_SIZE - 1U)
typedef struct {
    volatile uint16_t head, tail;
    uint8_t bytes[TX_SIZE];
} TxQueue;
static TxQueue tx2;
volatile uint32_t uart2_tx_bytes;
volatile uint32_t uart2_tx_dropped;

static uint8_t enqueue(USART_TypeDef *port, const char *text, uint8_t newline)
{
    if (!text || port != USART2) return 0;
    TxQueue *q = &tx2;
    volatile uint32_t *dropped = &uart2_tx_dropped;
    size_t n = strlen(text);
    if (n + newline >= TX_SIZE) { (*dropped)++; return 0; }
    uint32_t irq = __get_PRIMASK();
    __disable_irq();
    uint16_t free_bytes = (q->tail - q->head - 1U) & TX_MASK;
    if (free_bytes < n + newline) {
        (*dropped)++;
        __set_PRIMASK(irq);
        return 0; /* Never enqueue a partial frame. */
    }
    uint16_t head = q->head;
    for (size_t i = 0; i < n; i++) {
        q->bytes[head] = (uint8_t)text[i]; head = (head + 1U) & TX_MASK;
    }
    if (newline) { q->bytes[head] = '\n'; head = (head + 1U) & TX_MASK; }
    q->head = head;
    if (q->head != q->tail) port->CR1 |= USART_CR1_TXEIE;
    __set_PRIMASK(irq);
    return 1;
}
uint8_t UartLink_Send(USART_TypeDef *port, const char *text) { return enqueue(port, text, 0); }
uint8_t UartLink_SendLine(USART_TypeDef *port, const char *line) { return enqueue(port, line, 1); }
void UartLink_TxIRQ(USART_TypeDef *port)
{
    if (port != USART2) return;
    if (!(port->CR1 & USART_CR1_TXEIE) || !(port->SR & USART_SR_TXE)) return;
    TxQueue *q = &tx2;
    if (q->tail != q->head) {
        port->DR = q->bytes[q->tail];
        q->tail = (q->tail + 1U) & TX_MASK;
        uart2_tx_bytes++;
    }
    if (q->tail == q->head) port->CR1 &= ~USART_CR1_TXEIE;
}
