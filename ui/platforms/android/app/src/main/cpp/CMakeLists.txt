cmake_minimum_required(VERSION 3.22.1)
project(axiom_android C)
get_filename_component(ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../../../../../.." ABSOLUTE)
add_library(axiom_engine SHARED ui_jni.c
    ${ROOT}/axiom_adapter/axiom_runtime.c
    ${ROOT}/axiom_adapter/axiom_vm2.c
    ${ROOT}/axiom_adapter/axiom_num.c
    ${ROOT}/axiom_memory/axiom_memory.c)
target_include_directories(axiom_engine PRIVATE ${ROOT}/axiom_adapter ${ROOT}/axiom_memory)
set_property(TARGET axiom_engine PROPERTY C_STANDARD 11)
target_compile_options(axiom_engine PRIVATE -O2 -Wall -Wextra -Wpedantic -Werror)
target_link_options(axiom_engine PRIVATE "-Wl,-z,max-page-size=16384")
