cmake_minimum_required(VERSION 3.18)
project(atlas_native LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(Python 3.10 COMPONENTS Interpreter Development.Module REQUIRED)
execute_process(
  COMMAND "${Python_EXECUTABLE}" -m nanobind --cmake_dir
  OUTPUT_STRIP_TRAILING_WHITESPACE OUTPUT_VARIABLE nanobind_ROOT)
find_package(nanobind CONFIG REQUIRED)

nanobind_add_module(atlas_native NB_STATIC src/atlas_native.cpp)

if (MSVC)
  target_compile_options(atlas_native PRIVATE /O2 /fp:precise /openmp)
else()
  target_compile_options(atlas_native PRIVATE -O3)
endif()

install(TARGETS atlas_native LIBRARY DESTINATION .)
