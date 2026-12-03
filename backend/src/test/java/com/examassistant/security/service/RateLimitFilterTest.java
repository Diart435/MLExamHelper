package com.examassistant.security.service;

import io.github.bucket4j.Bandwidth;
import jakarta.servlet.FilterChain;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.time.Duration;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

class RateLimitFilterTest {

    @Test
    void withinLimit_passesAndDecrementsRemainingHeader() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);
        MockHttpServletRequest request = request("10.0.0.1");

        MockHttpServletResponse first = new MockHttpServletResponse();
        filter.doFilter(request, first, chain);

        MockHttpServletResponse second = new MockHttpServletResponse();
        filter.doFilter(request, second, chain);

        assertThat(first.getStatus()).isEqualTo(200);
        assertThat(first.getHeader("X-RateLimit-Remaining")).isEqualTo("14");
        assertThat(second.getHeader("X-RateLimit-Remaining")).isEqualTo("13");
        verify(chain, times(2)).doFilter(eq(request), any());
    }

    @Test
    void overLimit_returns429AndDoesNotCallChain() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);
        MockHttpServletRequest request = request("10.0.0.2");

        for (int i = 0; i < 15; i++) {
            filter.doFilter(request, new MockHttpServletResponse(), chain);
        }

        MockHttpServletResponse blocked = new MockHttpServletResponse();
        filter.doFilter(request, blocked, chain);

        assertThat(blocked.getStatus()).isEqualTo(429);
        assertThat(blocked.getContentType()).startsWith("application/json");
        assertThat(blocked.getContentAsString()).contains("Too many requests");
        assertThat(Integer.parseInt(blocked.getHeader("Retry-After"))).isGreaterThanOrEqualTo(1);
        verify(chain, times(15)).doFilter(eq(request), any());
    }

    @Test
    void differentClientIps_haveIndependentBuckets() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);

        MockHttpServletRequest firstClient = request("10.0.0.3");
        for (int i = 0; i < 15; i++) {
            filter.doFilter(firstClient, new MockHttpServletResponse(), chain);
        }

        MockHttpServletRequest secondClient = request("10.0.0.4");
        MockHttpServletResponse allowed = new MockHttpServletResponse();
        filter.doFilter(secondClient, allowed, chain);

        assertThat(allowed.getStatus()).isEqualTo(200);
        assertThat(allowed.getHeader("X-RateLimit-Remaining")).isEqualTo("14");
    }

    @Test
    void spoofedFirstForwardedForHop_cannotBypassLimit() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);

        for (int i = 0; i < 15; i++) {
            MockHttpServletRequest request = request("10.0.0.5");
            request.addHeader("X-Forwarded-For", "spoof-" + i + ", 203.0.113.5");
            filter.doFilter(request, new MockHttpServletResponse(), chain);
        }

        MockHttpServletRequest blockedRequest = request("10.0.0.5");
        blockedRequest.addHeader("X-Forwarded-For", "spoof-final, 203.0.113.5");
        MockHttpServletResponse blocked = new MockHttpServletResponse();
        filter.doFilter(blockedRequest, blocked, chain);

        assertThat(blocked.getStatus()).isEqualTo(429);
        verify(chain, times(15)).doFilter(any(), any());
    }

    @Test
    void realIpHeader_takesPriorityOverForwardedFor() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);

        for (int i = 0; i < 15; i++) {
            MockHttpServletRequest request = request("10.0.0.6");
            request.addHeader("X-Real-IP", "203.0.113.6");
            request.addHeader("X-Forwarded-For", "spoof-" + i);
            filter.doFilter(request, new MockHttpServletResponse(), chain);
        }

        MockHttpServletRequest blockedRequest = request("10.0.0.6");
        blockedRequest.addHeader("X-Real-IP", "203.0.113.6");
        blockedRequest.addHeader("X-Forwarded-For", "spoof-final");
        MockHttpServletResponse blocked = new MockHttpServletResponse();
        filter.doFilter(blockedRequest, blocked, chain);

        assertThat(blocked.getStatus()).isEqualTo(429);
        verify(chain, times(15)).doFilter(any(), any());
    }

    @Test
    void blankForwardedFor_fallsBackToRemoteAddress() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);

        for (int i = 0; i < 15; i++) {
            MockHttpServletRequest request = request("10.0.0.7");
            request.addHeader("X-Forwarded-For", "   ");
            filter.doFilter(request, new MockHttpServletResponse(), chain);
        }

        MockHttpServletRequest blockedRequest = request("10.0.0.7");
        blockedRequest.addHeader("X-Forwarded-For", "   ");
        MockHttpServletResponse blocked = new MockHttpServletResponse();
        filter.doFilter(blockedRequest, blocked, chain);

        assertThat(blocked.getStatus()).isEqualTo(429);
        verify(chain, times(15)).doFilter(any(), any());
    }

    @Test
    void infrastructurePaths_areNotRateLimited() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);

        String[] paths = {"/swagger-ui/index.html", "/actuator/health", "/v3/api-docs/swagger-config"};
        for (String path : paths) {
            for (int i = 0; i < 20; i++) {
                MockHttpServletRequest request = new MockHttpServletRequest("GET", path);
                request.setRemoteAddr("10.0.0.8");
                MockHttpServletResponse response = new MockHttpServletResponse();
                filter.doFilter(request, response, chain);
                assertThat(response.getStatus()).isEqualTo(200);
            }
        }

        verify(chain, times(60)).doFilter(any(), any());
    }

    @Test
    void authEndpoints_areRateLimited() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);

        for (int i = 0; i < 15; i++) {
            MockHttpServletRequest request = new MockHttpServletRequest("POST", "/api/auth/login");
            request.setRemoteAddr("10.0.0.9");
            filter.doFilter(request, new MockHttpServletResponse(), chain);
        }

        MockHttpServletRequest blockedRequest = new MockHttpServletRequest("POST", "/api/auth/login");
        blockedRequest.setRemoteAddr("10.0.0.9");
        MockHttpServletResponse blocked = new MockHttpServletResponse();
        filter.doFilter(blockedRequest, blocked, chain);

        assertThat(blocked.getStatus()).isEqualTo(429);
        verify(chain, times(15)).doFilter(any(), any());
    }

    @Test
    void bucketRefillsAfterConfiguredPeriod() throws Exception {
        Bandwidth bandwidth = Bandwidth.builder()
                .capacity(2)
                .refillGreedy(2, Duration.ofMillis(100))
                .build();
        RateLimitFilter filter = new RateLimitFilter(bandwidth);
        FilterChain chain = mock(FilterChain.class);
        MockHttpServletRequest request = request("10.0.0.10");

        filter.doFilter(request, new MockHttpServletResponse(), chain);
        filter.doFilter(request, new MockHttpServletResponse(), chain);

        MockHttpServletResponse blocked = new MockHttpServletResponse();
        filter.doFilter(request, blocked, chain);
        assertThat(blocked.getStatus()).isEqualTo(429);

        Thread.sleep(150);

        MockHttpServletResponse allowed = new MockHttpServletResponse();
        filter.doFilter(request, allowed, chain);

        assertThat(allowed.getStatus()).isEqualTo(200);
        assertThat(allowed.getHeader("X-RateLimit-Remaining")).isEqualTo("1");
        verify(chain, times(3)).doFilter(eq(request), any());
    }

    @Test
    void differentPathsFromSameIp_shareOneBucket() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);

        for (int i = 0; i < 15; i++) {
            MockHttpServletRequest request = new MockHttpServletRequest("GET", "/api/tests/" + i);
            request.setRemoteAddr("10.0.0.11");
            filter.doFilter(request, new MockHttpServletResponse(), chain);
        }

        MockHttpServletRequest blockedRequest = new MockHttpServletRequest("GET", "/api/courses");
        blockedRequest.setRemoteAddr("10.0.0.11");
        MockHttpServletResponse blocked = new MockHttpServletResponse();
        filter.doFilter(blockedRequest, blocked, chain);

        assertThat(blocked.getStatus()).isEqualTo(429);
        verify(chain, times(15)).doFilter(any(), any());
    }

    @Test
    void expiredWait_isNotReportedAsZero() throws Exception {
        RateLimitFilter filter = new RateLimitFilter();
        FilterChain chain = mock(FilterChain.class);
        MockHttpServletRequest request = request("10.0.0.12");

        for (int i = 0; i < 15; i++) {
            filter.doFilter(request, new MockHttpServletResponse(), chain);
        }

        MockHttpServletResponse blocked = new MockHttpServletResponse();
        filter.doFilter(request, blocked, chain);

        long retryAfter = Long.parseLong(blocked.getHeader("Retry-After"));
        assertThat(retryAfter).isBetween(1L, 4L);
        verify(chain, never()).doFilter(eq(request), eq(blocked));
    }

    private MockHttpServletRequest request(String remoteAddr) {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/api/tests");
        request.setRemoteAddr(remoteAddr);
        return request;
    }
}
