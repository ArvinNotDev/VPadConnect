cmake_minimum_required(VERSION 3.16)
if(NOT DEFINED CMAKE_TOOLCHAIN_FILE)
  if(DEFINED ENV{VITASDK})
    set(CMAKE_TOOLCHAIN_FILE "$ENV{VITASDK}/share/vita.toolchain.cmake" CACHE PATH "VitaSDK toolchain")
  else()
    message(FATAL_ERROR "Set VITASDK before configuring the Vita client")
  endif()
endif()
project(VPadConnectVita LANGUAGES C CXX ASM)
include("${VITASDK}/share/vita.cmake" REQUIRED)
find_package(Python3 COMPONENTS Interpreter REQUIRED)
execute_process(
  COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/validate_package.py"
          --assets "${CMAKE_CURRENT_SOURCE_DIR}"
  RESULT_VARIABLE VITA_ASSET_VALIDATION_RESULT
)
if(NOT VITA_ASSET_VALIDATION_RESULT EQUAL 0)
  message(FATAL_ERROR "Vita LiveArea asset validation failed")
endif()
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(VITA_APP_NAME "VPadConnect Vita")
set(VITA_TITLEID "VPCV00001")
set(VPADCONNECT_VERSION "0.3.0")
# Vita APP_VER is restricted to XX.YY; 00.30 represents app version 0.3.0.
set(VITA_VERSION "00.30")
set(VITA_MKSFOEX_FLAGS "${VITA_MKSFOEX_FLAGS} -d PARENTAL_LEVEL=1")
add_executable(VPadConnect
  src/main.cpp
  src/input_logic.cpp
  src/app_config.cpp
  src/network.cpp
  src/pthread_runtime.cpp
)
target_include_directories(VPadConnect PRIVATE include)
target_compile_definitions(VPadConnect PRIVATE "VPADCONNECT_VERSION=\"\${VPADCONNECT_VERSION}\"")
target_compile_options(VPadConnect PRIVATE $<$<COMPILE_LANGUAGE:CXX>:-g;-Wall;-Wextra;-Wno-unused-parameter>)
target_link_options(VPadConnect PRIVATE -Wl,--defsym=__sce_headroom=0x1000)
target_link_libraries(VPadConnect PRIVATE
  vita2d ssl crypto
  # Retain VitaSDK's pthread_setup init-array constructor, which initializes
  # pthread and newlib reentrancy before the application constructors run.
  -Wl,--whole-archive pthread -Wl,--no-whole-archive
  z
  SceGxm_stub SceDisplay_stub ScePgf_stub ScePvf_stub SceAppMgr_stub SceCommonDialog_stub
  SceNet_stub SceNetCtl_stub SceCtrl_stub SceTouch_stub
  SceSysmodule_stub SceKernelThreadMgr_stub SceLibKernel_stub
  SceSysmem_stub SceIofilemgr_stub
)
add_custom_command(TARGET VPadConnect POST_BUILD
  COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/check_pthread_runtime.py"
          --elf "$<TARGET_FILE:VPadConnect>"
          --nm "${VITASDK}/bin/arm-vita-eabi-nm"
          --objcopy "${VITASDK}/bin/arm-vita-eabi-objcopy"
          --objdump "${VITASDK}/bin/arm-vita-eabi-objdump"
  COMMENT "Checking Vita pthread initialization order and startup probe"
  VERBATIM
)
vita_create_self(VPadConnect.self VPadConnect UNSAFE)
vita_create_vpk(VPadConnect-Vita.vpk ${VITA_TITLEID} VPadConnect.self
  VERSION ${VITA_VERSION}
  NAME ${VITA_APP_NAME}
  FILE sce_sys/icon0.png sce_sys/icon0.png
  FILE sce_sys/pic0.png sce_sys/pic0.png
  FILE sce_sys/livearea/contents/bg.png sce_sys/livearea/contents/bg.png
  FILE sce_sys/livearea/contents/startup.png sce_sys/livearea/contents/startup.png
  FILE sce_sys/livearea/contents/logo0.png sce_sys/livearea/contents/logo0.png
  FILE sce_sys/livearea/contents/logo1.png sce_sys/livearea/contents/logo1.png
  FILE sce_sys/livearea/contents/template.xml sce_sys/livearea/contents/template.xml
)

add_custom_command(TARGET VPadConnect-Vita.vpk-vpk POST_BUILD
  COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/validate_package.py"
          --vpk "${CMAKE_CURRENT_BINARY_DIR}/VPadConnect-Vita.vpk"
  COMMENT "Validating Vita VPK contents"
  VERBATIM
)
