with open(r'D:\HK2 NAM 3\TTCSSTM\day2\ADAS\Core\Src\main.c', 'r', encoding='utf-8') as f:
    lines = f.readlines()

# Find the first /* USER CODE BEGIN PFP */
pfp_begin = -1
for i, l in enumerate(lines):
    if '/* USER CODE BEGIN PFP */' in l:
        pfp_begin = i
        break

# Find the real /* USER CODE BEGIN 0 */ (the second one)
code0_begin = -1
for i in range(len(lines) - 1, -1, -1):
    if '/* USER CODE BEGIN 0 */' in lines[i]:
        code0_begin = i
        break

clean_pfp_block = [
    '/* USER CODE BEGIN PFP */\n',
    'static void DWT_Init(void);\n',
    'static void delay_dwt_us(uint32_t us);\n',
    'static uint32_t read_ultrasonic_raw(void);\n',
    'static uint32_t get_filtered_distance(void);\n',
    'static void Update_Traffic_Lights(uint32_t dist);\n',
    'static void ADAS_SelfTest(void);\n',
    'static void UART_SendString(const char *s);\n',
    'static void Process_Turn_Signals(uint32_t now);\n',
    '/* USER CODE END PFP */\n',
    '\n',
    '/* Private user code ---------------------------------------------------------*/\n',
    '/* USER CODE BEGIN 0 */\n'
]

new_lines = lines[:pfp_begin] + clean_pfp_block + lines[code0_begin + 1:]

with open(r'D:\HK2 NAM 3\TTCSSTM\day2\ADAS\Core\Src\main.c', 'w', encoding='utf-8') as f:
    f.writelines(new_lines)

print("Cleaned up duplicate PFP block!")
