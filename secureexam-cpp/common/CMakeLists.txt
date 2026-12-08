add_library(common
    src/codec.cpp
    src/crypto.cpp
    src/messages.cpp
    src/state.cpp
)

target_include_directories(common PUBLIC 
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>
)

target_link_libraries(common PUBLIC
    OpenSSL::SSL
    OpenSSL::Crypto
    asio::asio
    nlohmann_json::nlohmann_json
)

if(WIN32)
    target_link_libraries(common PUBLIC ws2_32 mswsock iphlpapi)
endif()