add_executable(secureexam_server
    main.cpp
    server.cpp
    session.cpp
    scheduler.cpp
)

target_include_directories(secureexam_server PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})

target_link_libraries(secureexam_server PRIVATE common)

if(WIN32)
    target_link_libraries(secureexam_server PRIVATE ws2_32 mswsock iphlpapi)
endif()