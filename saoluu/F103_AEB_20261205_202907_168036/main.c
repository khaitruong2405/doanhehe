/* USER CODE BEGIN Header */

/**

  ******************************************************************************

  * @file           : main.c

  * @brief          : Hệ thống ADAS STM32F103C8T6 - Radar & ?èn Xi-nhan Ô tô

  *

  * SƠ ?Ồ CHÂN:

  *   - Xi-nhan TR?I (Trước Trái + Sau Trái)  -> Chân PB8 (Qua tro 1k theo so do thứ nhất)

  *   - Xi-nhan PHẢI (Trước Phải + Sau Phải)  -> Chân PB9 (Qua tro 1k theo so do thứ hai)

  *   - Cực Âm (-) của cả 4 đèn LED          -> Nối chung v? GND

  *   - TRIG (HC-SR04)                       -> Chân PB15

  *   - ECHO (HC-SR04)                       -> Chân PA8 (Chịu được 5V)



  *   - 3 ?èn cảnh báo khoảng cách           -> PB12 (??), PB13 (Vàng), PB14 (Xanh)

  ******************************************************************************

  */

/* USER CODE END Header */

/* Includes ------------------------------------------------------------------*/

#include "main.h"
#include "motor_control.h"
#include "uart_link.h"
#include "radar.h"
#include "radar_filter.h"
#include <stdio.h>
#include <string.h>

/* Private includes ----------------------------------------------------------*/

/* USER CODE BEGIN Includes */

/* USER CODE END Includes */

/* Private typedef -----------------------------------------------------------*/

/* USER CODE BEGIN PTD */

/* USER CODE END PTD */

/* Private define ------------------------------------------------------------*/

/* USER CODE BEGIN PD */

#define DISTANCE_INVALID    999U

#define FILTER_SIZE         3U

/* Chân cắm Cảm biến siêu âm / Radar */

#define RADAR_TRIG_PORT     GPIOB

#define RADAR_TRIG_PIN      GPIO_PIN_15

#define RADAR_ECHO_PORT     GPIOA

#define RADAR_ECHO_PIN      GPIO_PIN_8

/* 3 ?èn LED cảnh báo khoảng cách */

#define LED_RED             GPIO_PIN_12

#define LED_YELLOW          GPIO_PIN_13

#define LED_GREEN           GPIO_PIN_14

#define LED_ALL             (LED_RED | LED_YELLOW | LED_GREEN)

/* 2 Kênh đi?u khiển 4 ?èn Xi-nhan */

#define TURN_LEFT_PIN       GPIO_PIN_8  // ?i?u khiển 2 đèn xi-nhan TR?I

#define TURN_RIGHT_PIN      GPIO_PIN_9  // ?i?u khiển 2 đèn xi-nhan PHẢI

/* USER CODE END PD */

/* Private macro -------------------------------------------------------------*/

/* USER CODE BEGIN PM */

/* USER CODE END PM */

/* Private variables ---------------------------------------------------------*/

TIM_HandleTypeDef htim2;

UART_HandleTypeDef huart2;

/* USER CODE BEGIN PV */

char uart_buf[80];

/* Các biến giám sát trạng thái đo đạc */

volatile uint32_t current_distance = DISTANCE_INVALID;

volatile uint32_t radar_echo_us = 0U;

volatile uint32_t radar_attempts = 0U;

volatile uint32_t radar_valid_samples = 0U;

volatile uint32_t radar_status = 2U;

/* Biến nhận diện xi-nhan từ ngắt UART (Nhận từ ESP32-CYD) */

volatile uint8_t rx_byte = 0;

volatile uint32_t rear_distance_cm = 999U;
volatile uint8_t rear_alarm_active = 0U;
volatile char turn_signal_state = 'O'; // 'O'=Tắt, 'L'=Trái, 'R'=Phải, 'H'=Hazard

volatile uint32_t last_rx_time = 0;

volatile char last_rx_char = '-';

volatile uint32_t rx_char_count = 0;

/* Filtering is maintained separately for each sensor in radar.c. */

/* USER CODE END PV */

/* Private function prototypes -----------------------------------------------*/

void SystemClock_Config(void);

static void MX_GPIO_Init(void);

static void MX_USART2_UART_Init(void);
static void UART2_SendString(const char *s);


static void MX_TIM2_Init(void);

/* USER CODE BEGIN PFP */
static void DWT_Init(void);


static uint32_t get_filtered_distance(void);
static void Update_Traffic_Lights(uint32_t dist);
static void ADAS_SelfTest(void);
static void ADAS_Process_ObstacleAvoidance(uint32_t now);
/* USER CODE END PFP */
/* USER CODE BEGIN 0 */

/* Khoi dong bo dem chu ky phan cung Cortex-M3 DWT (chinh xac tuyet doi o 72MHz) */
static void DWT_Init(void)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    DWT->CYCCNT = 0;
}


/* Compatibility values for the dashboard: nearest of the two front sensors.
 * 999 means either front reading is missing/stale, never a clear road. */
static uint32_t get_filtered_distance(void)
{
    radar_attempts = radar_readings[0].attempts + radar_readings[1].attempts + radar_readings[2].attempts;
    radar_valid_samples = radar_readings[0].valid_samples + radar_readings[1].valid_samples + radar_readings[2].valid_samples;
    radar_echo_us = radar_readings[0].echo_us;
    uint32_t distance = Radar_FrontDistance();
    radar_status = distance == DISTANCE_INVALID ?
        (radar_readings[0].status != 0U ? radar_readings[0].status :
         (radar_readings[1].status != 0U ? radar_readings[1].status : 2U)) : 0U;
    return distance;
}
/* Dieu khien 3 Den LED canh bao & chan doan loi */
static void Update_Traffic_Lights(uint32_t dist)
{
    HAL_GPIO_WritePin(GPIOB, LED_ALL, GPIO_PIN_RESET);

    if (dist == DISTANCE_INVALID)
    {
        if (radar_status == 1U)
        {
            HAL_GPIO_WritePin(GPIOB, LED_YELLOW, GPIO_PIN_SET);
        }
        else if (radar_status == 2U)
        {
            HAL_GPIO_WritePin(GPIOB, LED_RED, GPIO_PIN_SET);
        }
        else if (radar_status == 3U)
        {
            HAL_GPIO_WritePin(GPIOB, LED_RED | LED_YELLOW, GPIO_PIN_SET);
        }
        else
        {
            static uint8_t b = 0;
            b = !b;
            if (b) HAL_GPIO_WritePin(GPIOB, LED_RED, GPIO_PIN_SET);
        }
    }
    else
    {
        if (dist <= 15U)
        {
            HAL_GPIO_WritePin(GPIOB, LED_RED, GPIO_PIN_SET);
        }
        else if (dist <= 30U)
        {
            HAL_GPIO_WritePin(GPIOB, LED_YELLOW, GPIO_PIN_SET);
        }
        else
        {
            HAL_GPIO_WritePin(GPIOB, LED_GREEN, GPIO_PIN_SET);
        }
    }
}

static void Process_Turn_Signals(uint32_t now)
{
    static uint32_t last_blink_time = 0;
    static uint8_t blink_state = 0;
    static char prev_state = 'O';

    /* 1. PHAN HOI TUC THI 0ms TRE KHI CO LENH DOI TRANG THAI TU ESP32-CYD */
    if (turn_signal_state != prev_state)
    {
        prev_state = turn_signal_state;
        if (turn_signal_state == 'O')
        {
            HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN | TURN_RIGHT_PIN, GPIO_PIN_RESET);
            blink_state = 0;
            return;
        }
        else
        {
            blink_state = 1;
            last_blink_time = now;
            if (turn_signal_state == 'L')
            {
                HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN, GPIO_PIN_SET);
                HAL_GPIO_WritePin(GPIOB, TURN_RIGHT_PIN, GPIO_PIN_RESET);
            }
            else if (turn_signal_state == 'R')
            {
                HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN, GPIO_PIN_RESET);
                HAL_GPIO_WritePin(GPIOB, TURN_RIGHT_PIN, GPIO_PIN_SET);
            }
            else if (turn_signal_state == 'H')
            {
                HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN | TURN_RIGHT_PIN, GPIO_PIN_SET);
            }
            return;
        }
    }

    if (turn_signal_state == 'O')
    {
        HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN | TURN_RIGHT_PIN, GPIO_PIN_RESET);
        blink_state = 0;
        return;
    }

    /* 2. DONG BO NHIP CHOP 180ms KHOP 100% VOI ESP32-CYD */
    if ((uint32_t)(now - last_blink_time) >= 180U)
    {
        last_blink_time = now;
        blink_state = !blink_state;

        switch (turn_signal_state)
        {
            case 'L':
                HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN, blink_state ? GPIO_PIN_SET : GPIO_PIN_RESET);
                HAL_GPIO_WritePin(GPIOB, TURN_RIGHT_PIN, GPIO_PIN_RESET);
                break;

            case 'R':
                HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN, GPIO_PIN_RESET);
                HAL_GPIO_WritePin(GPIOB, TURN_RIGHT_PIN, blink_state ? GPIO_PIN_SET : GPIO_PIN_RESET);
                break;

            case 'H':
                HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN | TURN_RIGHT_PIN, blink_state ? GPIO_PIN_SET : GPIO_PIN_RESET);
                break;

            case 'O':
            default:
                HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN | TURN_RIGHT_PIN, GPIO_PIN_RESET);
                break;
        }
    }
}

/* Report actual GPIO output latch after Process_Turn_Signals. No motor changes.
 * LAMP:sequence,stm_tick_ms,mode,mask,rising. Heartbeats never replay missed edges. */
static void Report_Turn_Lamps(uint32_t now)
{
    static uint32_t seq, last_ms;
    static uint8_t prev_mask = 0, initialized = 0;
    static char prev_mode = 'O';
    uint32_t odr = GPIOB->ODR;
    uint8_t mask = ((odr & TURN_LEFT_PIN) ? 1U : 0U) |
                   ((odr & TURN_RIGHT_PIN) ? 2U : 0U);
    char mode = turn_signal_state;
    uint8_t expected = mode=='L'?1U:mode=='R'?2U:mode=='H'?3U:0U;
    if (mask && mask != expected) return; /* ISR changed request; wait for applied output. */
    uint8_t changed = !initialized || mask!=prev_mask || mode!=prev_mode;
    uint8_t rising = (uint8_t)(mask && mask != prev_mask && (mask & ~prev_mask));
    if (changed || (uint32_t)(now-last_ms)>=100U) {
        char buf[48];
        int n=snprintf(buf,sizeof(buf),"LAMP:%lu,%lu,%c,%u,%u\n",
                       (unsigned long)++seq,(unsigned long)now,mode,(unsigned)mask,(unsigned)rising);
        if(n>0 && (size_t)n<sizeof(buf)) (void)UartLink_Send(USART2,buf);
        last_ms=now;
    }
    /* Even on TX drop, do not replay a previous edge as new. */
    prev_mask=mask;prev_mode=mode;initialized=1;
}

/* =============================================================================
 * HỆ THỐNG ADAS: PHANH KHẨN CẤP (AEB) & TỰ ĐỘNG NÉ VẬT CẢN (OBSTACLE AVOIDANCE)
 * =============================================================================
 */
/* Negative duty is physical FORWARD. No autonomous reverse without rear sensing. */
static uint8_t avoid_state, avoid_attempts;
static int8_t avoid_direction;
static uint32_t avoid_since;
static void ADAS_Process_ObstacleAvoidance(uint32_t now)
{
    int16_t left, right;
    Motor_GetUserPair(&left, &right);
    if (!motor_auto_mode || !adas_sensor_guard_enabled || left >= 0 || right >= 0) {
        if (avoid_state) { Motor_SetOverride(0); Motor_ResumeUser(); turn_signal_state='O'; }
        avoid_state=0; adas_active=0;
        return;
    }
    uint32_t front=Radar_FrontDistance(), near=Radar_SafetyDistance();
    uint32_t d_left = Radar_Distance(0), d_right = Radar_Distance(1), d_center = Radar_Distance(2);
    /* Nguong phanh ne: Center <= 5 cm hoac Left/Right < 5 cm. Loi RADAR_INVALID (999) dung xe. Bo qua 401 */
    uint8_t obstacle_near = (d_center != RADAR_NO_TARGET && d_center <= 5U) ||
                            (d_left != RADAR_NO_TARGET && d_left < 5U) ||
                            (d_right != RADAR_NO_TARGET && d_right < 5U) ||
                            (front == RADAR_INVALID);
    if (!avoid_state) {
        if (!obstacle_near) return;
        avoid_state=1; avoid_since=now; avoid_attempts=0;
        adas_active=1; Motor_SetOverride(1); Motor_SetDirect(0,0); turn_signal_state='H';
    }
    if (avoid_state==1 || avoid_state==3) {
        Motor_SetDirect(0,0);
        if ((uint32_t)(now-avoid_since) < (avoid_state==3 ? 700U : 250U)) return;
        /* Nguong thoat ne: tat ca cam bien phia truoc an toan >= 12 cm */
        if (front != RADAR_INVALID && near >= 12U) {
            avoid_state=0; adas_active=0; Motor_SetOverride(0); Motor_ResumeUser(); turn_signal_state='O'; return;
        }
        if (front==RADAR_INVALID || near<=4U || avoid_attempts>=6U) return;
        uint32_t l=Radar_Distance(0), r=Radar_Distance(1);
        if (l>=12U && l!=RADAR_INVALID && l>=r) avoid_direction=-1;
        else if(r>=12U && r!=RADAR_INVALID) avoid_direction=1;
        else return;
        int16_t duty=left==0 ? -right : (right==0 ? -left : (-left < -right ? -left : -right));
        if(duty>35) duty=35;
        if (avoid_direction<0) { Motor_SetDirect(0,-duty); turn_signal_state='L'; }
        else { Motor_SetDirect(-duty,0); turn_signal_state='R'; }
        avoid_state=2; avoid_since=now; avoid_attempts++;
    } else if (avoid_state==2) {
        if (front==RADAR_INVALID || near<=4U || (uint32_t)(now-avoid_since)>=250U) {
            Motor_SetDirect(0,0); avoid_state=3; avoid_since=now;
        }
    }
}

/* Tự kiểm tra đèn khi khởi động bo mạch */

static void ADAS_SelfTest(void)

{

    /* 1. Chớp 3 đèn khoảng cách (?? -> Vàng -> Xanh) */

    const uint16_t leds[3] = { LED_RED, LED_YELLOW, LED_GREEN };

    for (uint8_t i = 0; i < 3U; i++)

    {

        HAL_GPIO_WritePin(GPIOB, leds[i], GPIO_PIN_SET);

        HAL_Delay(150);

        HAL_GPIO_WritePin(GPIOB, leds[i], GPIO_PIN_RESET);

    }

    /* 2. Chớp thử 2 đèn xi-nhan Trái (PB8) 2 lần */

    for (uint8_t i = 0; i < 2U; i++)

    {

        HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN, GPIO_PIN_SET);

        HAL_Delay(150);

        HAL_GPIO_WritePin(GPIOB, TURN_LEFT_PIN, GPIO_PIN_RESET);

        HAL_Delay(100);

    }

    /* 3. Chớp thử 2 đèn xi-nhan Phải (PB9) 2 lần */

    for (uint8_t i = 0; i < 2U; i++)

    {

        HAL_GPIO_WritePin(GPIOB, TURN_RIGHT_PIN, GPIO_PIN_SET);

        HAL_Delay(150);

        HAL_GPIO_WritePin(GPIOB, TURN_RIGHT_PIN, GPIO_PIN_RESET);

        HAL_Delay(100);

    }

}

/* USER CODE END 0 */

/**

  * @brief  The application entry point.

  * @retval int

  */

int main(void)

{

  /* USER CODE BEGIN 1 */

  /* USER CODE END 1 */

  /* MCU Configuration--------------------------------------------------------*/

  /* Reset of all peripherals, Initializes the Flash interface and the Systick. */

 HAL_Init();

  /* USER CODE BEGIN Init */

  /* USER CODE END Init */

  /* Configure the system clock */

  SystemClock_Config();

  /* USER CODE BEGIN SysInit */

  /* USER CODE END SysInit */

  /* Initialize all configured peripherals */

  MX_GPIO_Init();
  if (Motor_Init() != HAL_OK) Error_Handler();

  MX_USART2_UART_Init();

  MX_TIM2_Init();

  /* USER CODE BEGIN 2 */

    /* Khởi động bộ đếm chu kỳ DWT */

    DWT_Init();
    Radar_Init();
    Radar_SetEnabled(1U);

    /* Khởi động TIM2 */

    HAL_TIM_Base_Start(&htim2);


    /* Kích hoạt ngắt nhận UART2 (kết nối ESP32-2432 CYD: PA2 TX, PA3 RX) */
    USART2->CR1 |= USART_CR1_RXNEIE;
    HAL_NVIC_SetPriority(USART2_IRQn, 2, 0);
    HAL_NVIC_EnableIRQ(USART2_IRQn);

    /* Chạy chớp đèn tự kiểm tra ban đầu */

    ADAS_SelfTest();

    uint32_t last_radar_time = 0;

    uint32_t prev_rx_count = 0;

  /* USER CODE END 2 */

    /* Infinite loop */
  /* USER CODE BEGIN WHILE */
    while (1)
    {
        Radar_SetEnabled(1U);
        Radar_Process();
        current_distance = get_filtered_distance();
        Motor_Process();
        uint32_t now = HAL_GetTick();

        /* 0. HỆ THỐNG ADAS: PHANH KHẨN CẤP & TỰ ĐỘNG NÉ VẬT CẢN */
        uint32_t avoid_irq=__get_PRIMASK();
        __disable_irq();
        ADAS_Process_ObstacleAvoidance(now);
        __set_PRIMASK(avoid_irq);

        /* 1. ĐO RADAR SIÊU ÂM (Mỗi 60 ms để phản ứng tức thì) */
        if ((uint32_t)(now - last_radar_time) >= 100U)
        {
            last_radar_time = now;
            current_distance = get_filtered_distance();
            Update_Traffic_Lights(current_distance);

            /* TỰ ĐỘNG CẢNH BÁO HAZARD KHI ĐANG ĐẬU GẦN VẬT CẢN (<= 15cm) */
            if (adas_sensor_guard_enabled && !adas_active)
            {
                static uint8_t park_warning = 0;
                if (current_distance != DISTANCE_INVALID && current_distance <= 15U)
                {
                    if (!park_warning)
                    {
                        park_warning = 1;
                        turn_signal_state = 'H';

                        UART2_SendString("H\n");
                    }
                }
                else if (park_warning && (current_distance > 18U || current_distance == DISTANCE_INVALID))
                {
                    park_warning = 0;
                    turn_signal_state = 'O';

                    UART2_SendString("O\n");
                }
            }

            snprintf(uart_buf, sizeof(uart_buf), "DIST:%lu\r\n", (unsigned long)current_distance);

            UART2_SendString(uart_buf);
            /* Rear warning is independent of front DIST and turn signals. */
            static uint8_t rear_state = 255U;
            rear_distance_cm = Radar_RearDistance();
            rear_alarm_active = RadarRearAlarm(rear_alarm_active, rear_distance_cm);
            uint8_t next_rear_state = rear_distance_cm == RADAR_INVALID ? 2U : rear_alarm_active;
            if (rear_alarm_active || next_rear_state != rear_state) {
                if (next_rear_state == 2U) snprintf(uart_buf, sizeof(uart_buf), "REAR:FAULT\r\n");
                else if (rear_alarm_active) snprintf(uart_buf, sizeof(uart_buf), "REAR:%lu\r\n", (unsigned long)rear_distance_cm);
                else snprintf(uart_buf, sizeof(uart_buf), "REAR:CLEAR\r\n");

                rear_state = next_rear_state;
            }
            snprintf(uart_buf, sizeof(uart_buf), "RADAR:%lu,%lu,%lu\r\n",
                (unsigned long)radar_readings[0].distance_cm,
                (unsigned long)radar_readings[1].distance_cm,
                (unsigned long)radar_readings[2].distance_cm);

            UART2_SendString(uart_buf);
        }

        now = HAL_GetTick();

        /* 2. WATCHDOG BẢO VỆ ?ÈN XI-NHAN */

        Process_Turn_Signals(now);
        Report_Turn_Lamps(HAL_GetTick());

        /* 3. CHỈ B?O TRẠNG TH?I UART QUA LED PC13:

         * - Nếu ?ANG NHẬN DỮ LIỆU (gói tin đến liên tục): LED PC13 chớp nháy liên tục theo từng byte!

         * - Nếu CHƯA NHẬN ?ƯỢC GÌ (rx_char_count == 0 hoặc im lặng > 400ms): 

         *   LED PC13 nhấp nháy cực chậm (1.5 giây chớp 1 lần 50ms) báo chip đang ở chế độ CHỜ.

         */

        if ((uint32_t)(now - last_rx_time) <= 400U && rx_char_count > 0)

        {

            if (rx_char_count != prev_rx_count)

            {

                prev_rx_count = rx_char_count;

                HAL_GPIO_TogglePin(GPIOC, GPIO_PIN_13);

            }

        }

        else

        {

            /* PC13 là Active-LOW: 0 = BẬT, 1 = TẮT */

            if ((now % 1500U) < 50U)

            {

                HAL_GPIO_WritePin(GPIOC, GPIO_PIN_13, GPIO_PIN_RESET);

            }

            else

            {

                HAL_GPIO_WritePin(GPIOC, GPIO_PIN_13, GPIO_PIN_SET);

            }

        }

    /* USER CODE END WHILE */

    /* USER CODE BEGIN 3 */

    }

  /* USER CODE END 3 */

}

/**

  * @brief System Clock Configuration

  * @retval None

  */

void SystemClock_Config(void)

{

  RCC_OscInitTypeDef RCC_OscInitStruct = {0};

  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

  /** Initializes the RCC Oscillators according to the specified parameters

  * in the RCC_OscInitTypeDef structure.

  */

  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSE;

  RCC_OscInitStruct.HSEState = RCC_HSE_ON;

  RCC_OscInitStruct.HSEPredivValue = RCC_HSE_PREDIV_DIV1;

  RCC_OscInitStruct.HSIState = RCC_HSI_ON;

  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;

  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSE;

  RCC_OscInitStruct.PLL.PLLMUL = RCC_PLL_MUL9;

  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK)

  {

    Error_Handler();

  }

  /** Initializes the CPU, AHB and APB buses clocks

  */

  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK

                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2;

  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;

  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV1;

  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV2;

  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV1;

  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_2) != HAL_OK)

  {

    Error_Handler();

  }

}

/**

  * @brief TIM2 Initialization Function

  * @param None

  * @retval None

  */

/**
  * @brief USART2 Initialization Function (PA2 TX, PA3 RX @ 115200 8-N-1 cho ESP32-2432 CYD)
  */
static void MX_USART2_UART_Init(void)
{
  huart2.Instance = USART2;
  huart2.Init.BaudRate = 115200;
  huart2.Init.WordLength = UART_WORDLENGTH_8B;
  huart2.Init.StopBits = UART_STOPBITS_1;
  huart2.Init.Parity = UART_PARITY_NONE;
  huart2.Init.Mode = UART_MODE_TX_RX;
  huart2.Init.HwFlowCtl = UART_HWCONTROL_NONE;
  huart2.Init.OverSampling = UART_OVERSAMPLING_16;
  if (HAL_UART_Init(&huart2) != HAL_OK)
  {
    Error_Handler();
  }
}

static void UART2_SendString(const char *s)
{
    UartLink_Send(USART2, s);
}

static void MX_TIM2_Init(void)

{

  /* USER CODE BEGIN TIM2_Init 0 */

  /* USER CODE END TIM2_Init 0 */

  TIM_ClockConfigTypeDef sClockSourceConfig = {0};

  TIM_MasterConfigTypeDef sMasterConfig = {0};

  /* USER CODE BEGIN TIM2_Init 1 */

  /* USER CODE END TIM2_Init 1 */

  htim2.Instance = TIM2;

  htim2.Init.Prescaler = 71;

  htim2.Init.CounterMode = TIM_COUNTERMODE_UP;

  htim2.Init.Period = 65535;

  htim2.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;

  htim2.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_DISABLE;

  if (HAL_TIM_Base_Init(&htim2) != HAL_OK)

  {

    Error_Handler();

  }

  sClockSourceConfig.ClockSource = TIM_CLOCKSOURCE_INTERNAL;

  if (HAL_TIM_ConfigClockSource(&htim2, &sClockSourceConfig) != HAL_OK)

  {

    Error_Handler();

  }

  sMasterConfig.MasterOutputTrigger = TIM_TRGO_RESET;

  sMasterConfig.MasterSlaveMode = TIM_MASTERSLAVEMODE_DISABLE;

  if (HAL_TIMEx_MasterConfigSynchronization(&htim2, &sMasterConfig) != HAL_OK)

  {

    Error_Handler();

  }

  /* USER CODE BEGIN TIM2_Init 2 */

  /* USER CODE END TIM2_Init 2 */

}

/**

  * @brief Reserved

  * @param None

  * @retval None

  */



/**

  * @brief GPIO Initialization Function

  * @param None

  * @retval None

  */

static void MX_GPIO_Init(void)

{

  GPIO_InitTypeDef GPIO_InitStruct = {0};

  /* GPIO Ports Clock Enable */

  __HAL_RCC_GPIOC_CLK_ENABLE();

  __HAL_RCC_GPIOD_CLK_ENABLE();

  __HAL_RCC_GPIOA_CLK_ENABLE();

  __HAL_RCC_GPIOB_CLK_ENABLE();

  /*Configure GPIO pin Output Level */

  HAL_GPIO_WritePin(GPIOC, GPIO_PIN_13, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */

  HAL_GPIO_WritePin(GPIOA, GPIO_PIN_0|GPIO_PIN_1|GPIO_PIN_4|GPIO_PIN_5

                          |GPIO_PIN_7, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */

  HAL_GPIO_WritePin(GPIOB, GPIO_PIN_12|GPIO_PIN_13|GPIO_PIN_14|RADAR_TRIG_PIN

                          |GPIO_PIN_8|GPIO_PIN_9, GPIO_PIN_RESET);

  /*Configure GPIO pin : PC13 */

  GPIO_InitStruct.Pin = GPIO_PIN_13;

  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;

  GPIO_InitStruct.Pull = GPIO_NOPULL;

  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;

  HAL_GPIO_Init(GPIOC, &GPIO_InitStruct);

  /*Configure GPIO pins : PA0 PA1 PA4 PA5

                           PA7 */

  GPIO_InitStruct.Pin = GPIO_PIN_0|GPIO_PIN_1|GPIO_PIN_4|GPIO_PIN_5

                          |GPIO_PIN_7;

  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;

  GPIO_InitStruct.Pull = GPIO_NOPULL;

  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;

  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /*Configure GPIO pin : PA2 */

  GPIO_InitStruct.Pin = GPIO_PIN_2;

  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;

  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_HIGH;

  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /*Configure GPIO pin : PA3 */

  GPIO_InitStruct.Pin = GPIO_PIN_3;

  GPIO_InitStruct.Mode = GPIO_MODE_INPUT;

  GPIO_InitStruct.Pull = GPIO_NOPULL;

  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /*Configure GPIO pins : PB12 PB13 PB14 RADAR_TRIG_PIN

                           PB8 PB9 */

  GPIO_InitStruct.Pin = GPIO_PIN_12|GPIO_PIN_13|GPIO_PIN_14|RADAR_TRIG_PIN

                          |GPIO_PIN_8|GPIO_PIN_9;

  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;

  GPIO_InitStruct.Pull = GPIO_NOPULL;

  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;

  HAL_GPIO_Init(GPIOB, &GPIO_InitStruct);

  /*Configure GPIO pin : RADAR_ECHO_PIN */

  GPIO_InitStruct.Pin = RADAR_ECHO_PIN;

  GPIO_InitStruct.Mode = GPIO_MODE_INPUT;

  GPIO_InitStruct.Pull = GPIO_NOPULL;

  HAL_GPIO_Init(RADAR_ECHO_PORT, &GPIO_InitStruct);

}

/* USER CODE BEGIN 4 */

/* USER CODE END 4 */

/**

  * @brief  This function is executed in case of error occurrence.

  * @retval None

  */

void Error_Handler(void)

{

  /* USER CODE BEGIN Error_Handler_Debug */

  /* User can add his own implementation to report the HAL error return state */

  Motor_EmergencyStop();
  __disable_irq();

  while (1)

  {

  }

  /* USER CODE END Error_Handler_Debug */

}

#ifdef  USE_FULL_ASSERT

/**

  * @brief  Reports the name of the source file and the source line number

  *         where the assert_param error has occurred.

  * @param  file: pointer to the source file name

  * @param  line: assert_param error line source number

  * @retval None

  */

void assert_failed(uint8_t *file, uint32_t line)

{

  /* USER CODE BEGIN 6 */

  /* User can add his own implementation to report the file name and line number,

     ex: printf("Wrong parameters value: file %s on line %d\r\n", file, line) */

  /* USER CODE END 6 */

}

#endif /* USE_FULL_ASSERT */

/************************ (C) COPYRIGHT STMicroelectronics *****END OF FILE****/

