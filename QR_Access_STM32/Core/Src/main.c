



#include "main.h"
#include "usb_device.h"



#include "usbd_cdc_if.h"
#include <string.h>


















TIM_HandleTypeDef htim2;


extern volatile uint8_t qr_ready;
extern char qr_line[32];

#define MAX_USERS 20
#define MAX_CODE_LENGTH 16
#define SERVO_CLOSED 1250
#define SERVO_OPEN   1750

static uint8_t servo_door_open = 0;
static uint32_t servo_open_time = 0;

static char authorized_users[MAX_USERS][MAX_CODE_LENGTH] = {
    "TEST001"
};

static uint8_t user_count = 1;




void SystemClock_Config(void);
static void MX_GPIO_Init(void);
static void MX_TIM2_Init(void);










int main(void)
{

  

  

  

  
  HAL_Init();

  

  

  
  SystemClock_Config();

  

  

  
  MX_GPIO_Init();
  MX_USB_DEVICE_Init();
  MX_TIM2_Init();
  
  HAL_TIM_PWM_Start(&htim2, TIM_CHANNEL_1);

  __HAL_TIM_SET_COMPARE(
      &htim2,
      TIM_CHANNEL_1,
      SERVO_CLOSED
  );
  


  
  
  while (1)
  {
      

      

      
      if (qr_ready)
      {
          char command[32];

          __disable_irq();

          memcpy(command, qr_line, sizeof(command));
          qr_ready = 0;

          __enable_irq();

          command[31] = '\0';

          const char *response = "ERROR\r\n";

          
          if (strcmp(command, "CLEAR") == 0)
          {
              memset(
                  authorized_users,
                  0,
                  sizeof(authorized_users)
              );

              user_count = 0;
              response = "OK CLEARED\r\n";
          }

          
          else if (strncmp(command, "ADD ", 4) == 0)
          {
              const char *code = command + 4;
              size_t length = strlen(code);
              uint8_t exists = 0;

              for (uint8_t i = 0; i < user_count; i++)
              {
                  if (strcmp(authorized_users[i], code) == 0)
                  {
                      exists = 1;
                      break;
                  }
              }

              if (length == 0 ||
                  length >= MAX_CODE_LENGTH)
              {
                  response = "ERROR INVALID CODE\r\n";
              }
              else if (exists)
              {
                  response = "OK EXISTS\r\n";
              }
              else if (user_count >= MAX_USERS)
              {
                  response = "ERROR FULL\r\n";
              }
              else
              {
                  strcpy(
                      authorized_users[user_count],
                      code
                  );

                  user_count++;
                  response = "OK ADDED\r\n";
              }
          }

          
          else if (strncmp(command, "DEL ", 4) == 0)
          {
              const char *code = command + 4;
              uint8_t found = 0;

              for (uint8_t i = 0; i < user_count; i++)
              {
                  if (strcmp(authorized_users[i], code) == 0)
                  {
                      for (uint8_t j = i;
                           j + 1 < user_count;
                           j++)
                      {
                          strcpy(
                              authorized_users[j],
                              authorized_users[j + 1]
                          );
                      }

                      user_count--;
                      found = 1;
                      break;
                  }
              }

              response = found ?
                  "OK REMOVED\r\n" :
                  "ERROR NOT FOUND\r\n";
          }

          
          else
          {
              const char *code = command;

              uint8_t is_check =
                  (strncmp(command, "CHECK ", 6) == 0);

              if (is_check)
              {
                  code = command + 6;
              }

              uint8_t authorized = 0;

              for (uint8_t i = 0; i < user_count; i++)
              {
                  if (strcmp(authorized_users[i], code) == 0)
                  {
                      authorized = 1;
                      break;
                  }
              }

              if (authorized)
              {
                  response = "ACCESS AUTORISE\r\n";

                  
                  if (is_check)
                  {
                      __HAL_TIM_SET_COMPARE(
                          &htim2,
                          TIM_CHANNEL_1,
                          SERVO_OPEN
                      );

                      servo_door_open = 1;
                      servo_open_time = HAL_GetTick();
                  }
              }
              else
              {
                  response = "ACCESS REFUSE\r\n";
              }
          }

          
          uint32_t start = HAL_GetTick();
          uint8_t result;

          do
          {
              result = CDC_Transmit_FS(
                  (uint8_t *)response,
                  (uint16_t)strlen(response)
              );

              if (result != USBD_BUSY)
              {
                  break;
              }

              HAL_Delay(5);

          } while (HAL_GetTick() - start < 500);
      }

      
      if (servo_door_open &&
          (HAL_GetTick() - servo_open_time >= 5000))
      {
          __HAL_TIM_SET_COMPARE(
              &htim2,
              TIM_CHANNEL_1,
              SERVO_CLOSED
          );

          servo_door_open = 0;
      }

      HAL_Delay(10);

  }
  

  }




void SystemClock_Config(void)
{
  RCC_OscInitTypeDef RCC_OscInitStruct = {0};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};
  RCC_PeriphCLKInitTypeDef PeriphClkInit = {0};

  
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
  PeriphClkInit.PeriphClockSelection = RCC_PERIPHCLK_USB;
  PeriphClkInit.UsbClockSelection = RCC_USBCLKSOURCE_PLL_DIV1_5;
  if (HAL_RCCEx_PeriphCLKConfig(&PeriphClkInit) != HAL_OK)
  {
    Error_Handler();
  }
}


static void MX_TIM2_Init(void)
{

  

  

  TIM_ClockConfigTypeDef sClockSourceConfig = {0};
  TIM_MasterConfigTypeDef sMasterConfig = {0};
  TIM_OC_InitTypeDef sConfigOC = {0};

  

  
  htim2.Instance = TIM2;
  htim2.Init.Prescaler = 71;
  htim2.Init.CounterMode = TIM_COUNTERMODE_UP;
  htim2.Init.Period = 19999;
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
  if (HAL_TIM_PWM_Init(&htim2) != HAL_OK)
  {
    Error_Handler();
  }
  sMasterConfig.MasterOutputTrigger = TIM_TRGO_RESET;
  sMasterConfig.MasterSlaveMode = TIM_MASTERSLAVEMODE_DISABLE;
  if (HAL_TIMEx_MasterConfigSynchronization(&htim2, &sMasterConfig) != HAL_OK)
  {
    Error_Handler();
  }
  sConfigOC.OCMode = TIM_OCMODE_PWM1;
  sConfigOC.Pulse = 0;
  sConfigOC.OCPolarity = TIM_OCPOLARITY_HIGH;
  sConfigOC.OCFastMode = TIM_OCFAST_DISABLE;
  if (HAL_TIM_PWM_ConfigChannel(&htim2, &sConfigOC, TIM_CHANNEL_1) != HAL_OK)
  {
    Error_Handler();
  }
  

  
  HAL_TIM_MspPostInit(&htim2);

}


static void MX_GPIO_Init(void)
{
  GPIO_InitTypeDef GPIO_InitStruct = {0};
  

  

  
  __HAL_RCC_GPIOC_CLK_ENABLE();
  __HAL_RCC_GPIOD_CLK_ENABLE();
  __HAL_RCC_GPIOA_CLK_ENABLE();

  
  HAL_GPIO_WritePin(GPIOC, GPIO_PIN_13, GPIO_PIN_SET);

  
  GPIO_InitStruct.Pin = GPIO_PIN_13;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(GPIOC, &GPIO_InitStruct);

  

  
}






void Error_Handler(void)
{
  
  
  __disable_irq();
  while (1)
  {
  }
  
}
#ifdef USE_FULL_ASSERT

void assert_failed(uint8_t *file, uint32_t line)
{
  
  
  
}
#endif 
