#ifndef STM32F1XX_HAL_H
#define STM32F1XX_HAL_H
#include <stdint.h>
typedef struct { volatile uint32_t BRR, BSRR; } GPIO_TypeDef;
typedef struct { volatile uint32_t SR; } TIM_TypeDef;
typedef struct { uint32_t CFGR; } RCC_TypeDef;
typedef struct { uint32_t DEMCR; } CoreDebug_Type;
typedef struct { uint32_t CTRL, CYCCNT; } DWT_Type;
typedef struct { uint32_t Pin, Mode, Pull, Speed; } GPIO_InitTypeDef;
typedef struct { TIM_TypeDef *Instance; struct { uint32_t Prescaler, CounterMode, Period, ClockDivision, AutoReloadPreload; } Init; } TIM_HandleTypeDef;
typedef enum { HAL_OK=0, HAL_ERROR=1 } HAL_StatusTypeDef;
typedef enum { GPIO_PIN_RESET=0, GPIO_PIN_SET=1 } GPIO_PinState;
extern GPIO_TypeDef mock_gpio_a,mock_gpio_b;
extern TIM_TypeDef mock_tim;
extern RCC_TypeDef mock_rcc;
extern CoreDebug_Type mock_core;
extern DWT_Type mock_dwt;
extern uint32_t SystemCoreClock, mock_tick, mock_irq;
extern GPIO_PinState mock_echo;
#define GPIOA (&mock_gpio_a)
#define GPIOB (&mock_gpio_b)
#define TIM3 (&mock_tim)
#define RCC (&mock_rcc)
#define CoreDebug (&mock_core)
#define DWT (&mock_dwt)
#define GPIO_PIN_0 (1U<<0)
#define GPIO_PIN_1 (1U<<1)
#define GPIO_PIN_4 (1U<<4)
#define GPIO_PIN_5 (1U<<5)
#define GPIO_PIN_6 (1U<<6)
#define GPIO_PIN_7 (1U<<7)
#define GPIO_PIN_8 (1U<<8)
#define GPIO_PIN_10 (1U<<10)
#define GPIO_PIN_11 (1U<<11)
#define GPIO_PIN_15 (1U<<15)
#define GPIO_MODE_OUTPUT_PP 1U
#define GPIO_MODE_IT_RISING_FALLING 2U
#define GPIO_NOPULL 0U
#define GPIO_SPEED_FREQ_HIGH 1U
#define RCC_CFGR_PPRE1 0x700U
#define RCC_HCLK_DIV1 0U
#define TIM_SR_UIF 1U
#define TIM_COUNTERMODE_UP 0U
#define TIM_CLOCKDIVISION_DIV1 0U
#define TIM_AUTORELOAD_PRELOAD_ENABLE 1U
#define TIM3_IRQn 3
#define EXTI9_5_IRQn 5
#define EXTI15_10_IRQn 10
#define CoreDebug_DEMCR_TRCENA_Msk 1U
#define DWT_CTRL_CYCCNTENA_Msk 1U
#define __HAL_RCC_GPIOA_CLK_ENABLE() ((void)0)
#define __HAL_RCC_GPIOB_CLK_ENABLE() ((void)0)
#define __HAL_RCC_TIM3_CLK_ENABLE() ((void)0)
#define __HAL_RCC_AFIO_CLK_ENABLE() ((void)0)
#define __HAL_GPIO_EXTI_CLEAR_IT(x) ((void)(x))
static inline uint32_t __get_PRIMASK(void){return mock_irq;}
static inline void __disable_irq(void){mock_irq=1U;}
static inline void __set_PRIMASK(uint32_t n){mock_irq=n;}
static inline uint32_t HAL_GetTick(void){return mock_tick;}
static inline void HAL_Delay(uint32_t n){mock_tick+=n;}
static inline uint32_t HAL_RCC_GetPCLK1Freq(void){return 36000000U;}
static inline void HAL_GPIO_WritePin(GPIO_TypeDef *p,uint16_t n,GPIO_PinState s){(void)p;(void)n;(void)s;}
static inline GPIO_PinState HAL_GPIO_ReadPin(GPIO_TypeDef *p,uint16_t n){(void)p;(void)n;return mock_echo;}
static inline void HAL_GPIO_Init(GPIO_TypeDef *p,GPIO_InitTypeDef *c){(void)p;(void)c;}
static inline void HAL_NVIC_SetPriority(int i,int a,int b){(void)i;(void)a;(void)b;}
static inline void HAL_NVIC_EnableIRQ(int i){(void)i;}
static inline void HAL_NVIC_DisableIRQ(int i){(void)i;}
static inline HAL_StatusTypeDef HAL_TIM_Base_Init(TIM_HandleTypeDef *t){(void)t;return HAL_OK;}
static inline HAL_StatusTypeDef HAL_TIM_Base_Start_IT(TIM_HandleTypeDef *t){(void)t;return HAL_OK;}
#endif
