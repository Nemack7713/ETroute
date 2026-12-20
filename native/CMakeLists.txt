cmake_minimum_required(VERSION 3.22)
project(etroute_native_supervisor LANGUAGES CXX)

add_library(etroute_native_supervisor STATIC
    src/native_supervisor.cpp
)

set_target_properties(etroute_native_supervisor PROPERTIES
    POSITION_INDEPENDENT_CODE ON
)

target_include_directories(etroute_native_supervisor
    PUBLIC
        ${CMAKE_CURRENT_SOURCE_DIR}/include
)

target_compile_features(etroute_native_supervisor PUBLIC cxx_std_20)

target_compile_options(etroute_native_supervisor PRIVATE
    -Wall
    -Wextra
    -Wpedantic
    -Werror
)

if(ANDROID)
    add_library(etroute_native_supervisor_jni SHARED
        src/jni_native_supervisor.cpp
    )

    target_include_directories(etroute_native_supervisor_jni
        PRIVATE
            ${CMAKE_CURRENT_SOURCE_DIR}/include
    )

    target_compile_features(etroute_native_supervisor_jni PRIVATE cxx_std_20)

    target_compile_options(etroute_native_supervisor_jni PRIVATE
        -Wall
        -Wextra
        -Wpedantic
        -Werror
    )

    target_link_libraries(etroute_native_supervisor_jni
        PRIVATE
            etroute_native_supervisor
    )

    # Android NDK r27: align all JNI PT_LOAD segments for 16 KB devices.
    target_link_options(etroute_native_supervisor_jni PRIVATE
        "-Wl,-z,max-page-size=16384"
        "-Wl,-z,common-page-size=16384"
    )

    set_target_properties(etroute_native_supervisor_jni PROPERTIES
        OUTPUT_NAME "etroute_native_supervisor"
    )
endif()

option(ETROUTE_BUILD_NATIVE_TESTS "Build native supervisor and JNI ABI contract tests" OFF)

if(ETROUTE_BUILD_NATIVE_TESTS)
    enable_testing()
    add_test(NAME cancellation COMMAND etroute_cancellation_test)
    add_test(NAME supervisor_smoke COMMAND etroute_native_supervisor_smoke)
    add_test(NAME jni_abi COMMAND etroute_jni_abi_contract_test)
    if(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND NOT ANDROID)
        add_executable(etroute_launch_error_pipe_test tests/launch_error_pipe_test.cpp)
        target_link_libraries(etroute_launch_error_pipe_test PRIVATE etroute_native_supervisor)
        target_compile_features(etroute_launch_error_pipe_test PRIVATE cxx_std_20)
        target_compile_options(etroute_launch_error_pipe_test PRIVATE -Wall -Wextra -Wpedantic -Werror)
        target_link_options(etroute_launch_error_pipe_test PRIVATE -Wl,--wrap=write -Wl,--wrap=read)
        add_test(NAME launch_error_pipe COMMAND etroute_launch_error_pipe_test)
        set_tests_properties(launch_error_pipe PROPERTIES TIMEOUT 15)
        add_executable(etroute_bounded_reap_test tests/bounded_reap_test.cpp)
        target_link_libraries(etroute_bounded_reap_test PRIVATE etroute_native_supervisor)
        target_compile_features(etroute_bounded_reap_test PRIVATE cxx_std_20)
        target_compile_options(etroute_bounded_reap_test PRIVATE -Wall -Wextra -Wpedantic -Werror)
        target_link_options(etroute_bounded_reap_test PRIVATE -Wl,--wrap=write -Wl,--wrap=waitpid -Wl,--wrap=kill)
        add_test(NAME bounded_reap COMMAND etroute_bounded_reap_test)
        set_tests_properties(bounded_reap PROPERTIES TIMEOUT 45)
    endif()
    add_executable(etroute_cancellation_test tests/cancellation_test.cpp)
    target_link_libraries(etroute_cancellation_test PRIVATE etroute_native_supervisor)
    target_compile_features(etroute_cancellation_test PRIVATE cxx_std_20)

    add_executable(etroute_native_supervisor_smoke
        tests/native_supervisor_smoke.cpp
    )
    target_link_libraries(etroute_native_supervisor_smoke
        PRIVATE
            etroute_native_supervisor
    )

    add_executable(etroute_jni_abi_contract_test
        tests/jni_abi_contract_test.cpp
    )
    target_include_directories(etroute_jni_abi_contract_test
        PRIVATE
            ${CMAKE_CURRENT_SOURCE_DIR}/include
    )
    target_compile_features(etroute_jni_abi_contract_test PRIVATE cxx_std_20)
    target_compile_options(etroute_jni_abi_contract_test PRIVATE
        -Wall
        -Wextra
        -Wpedantic
        -Werror
    )
endif()
