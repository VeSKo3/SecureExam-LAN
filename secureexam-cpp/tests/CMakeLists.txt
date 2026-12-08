enable_testing()

add_executable(test_codec test_codec.cpp)
target_link_libraries(test_codec PRIVATE common)

add_executable(test_state test_state.cpp)
target_link_libraries(test_state PRIVATE common)

add_executable(test_crypto test_crypto.cpp)
target_link_libraries(test_crypto PRIVATE common)

add_test(NAME CodecRoundtrip COMMAND test_codec)
add_test(NAME StateMachine COMMAND test_state)
add_test(NAME CryptoTamper COMMAND test_crypto)