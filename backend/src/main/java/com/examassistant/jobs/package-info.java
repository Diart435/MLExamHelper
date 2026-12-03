@ApplicationModule(allowedDependencies = {
        "tests :: entity",
        "tests :: enums",
        "tests :: repository",
        "common",
        "materials",
        "messaging",
        "messaging :: enums"
})
package com.examassistant.jobs;

import org.springframework.modulith.ApplicationModule;