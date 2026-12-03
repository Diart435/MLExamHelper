@ApplicationModule(allowedDependencies = {
        "common",
        "courses",
        "security",
        "tests :: entity"
})
package com.examassistant.summary;

import org.springframework.modulith.ApplicationModule;