package com.examassistant.auth.controller;

import com.examassistant.auth.DTO.AuthResult;
import com.examassistant.auth.DTO.IssuedTokens;
import com.examassistant.auth.service.AuthService;
import com.examassistant.auth.service.RefreshTokenService;
import com.examassistant.auth.service.UserService;
import com.examassistant.auth.service.VkAuthService;
import com.examassistant.common.exception.InvalidTokenException;
import com.examassistant.security.service.JwtService;
import com.examassistant.security.service.TokenBlacklistService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.mock.web.MockHttpServletResponse;

import java.time.Duration;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class AuthControllerTest {

    @Mock
    private AuthService authService;

    @Mock
    private RefreshTokenService refreshTokenService;

    @Mock
    private VkAuthService vkAuthService;

    @Mock
    private JwtService jwtService;

    @Mock
    private UserService userService;

    @Mock
    private TokenBlacklistService blacklistService;

    private AuthController controller;

    @BeforeEach
    void setUp() {
        controller = new AuthController(
                authService,
                refreshTokenService,
                vkAuthService,
                jwtService,
                userService,
                blacklistService
        );
    }

    @Test
    void refresh_setsCookieWithRotatedRefreshTokenAndConfiguredTtl() {
        when(authService.refresh("old-refresh-token"))
                .thenReturn(new IssuedTokens("new-access-token", "new-refresh-token"));
        MockHttpServletResponse response = new MockHttpServletResponse();

        ResponseEntity<AuthResult> result = controller.refresh("old-refresh-token", response, 14);

        assertThat(result.getBody()).isNotNull();
        assertThat(result.getBody().getAccessToken()).isEqualTo("new-access-token");

        String setCookie = response.getHeader(HttpHeaders.SET_COOKIE);
        assertThat(setCookie).contains("refresh_token=new-refresh-token");
        assertThat(setCookie).doesNotContain("refresh_token=old-refresh-token");
        assertThat(setCookie).contains("Max-Age=" + Duration.ofDays(14).toSeconds());
    }

    @Test
    void refresh_withoutCookie_throwsInvalidTokenException() {
        MockHttpServletResponse response = new MockHttpServletResponse();

        assertThatThrownBy(() -> controller.refresh(null, response, 7))
                .isInstanceOf(InvalidTokenException.class);
        verifyNoInteractions(authService);
    }

    @Test
    void logout_clearsRefreshCookie() {
        MockHttpServletResponse response = new MockHttpServletResponse();

        controller.logout("refresh-token", null, response);

        verify(authService).logout("refresh-token");
        String setCookie = response.getHeader(HttpHeaders.SET_COOKIE);
        assertThat(setCookie).contains("refresh_token=");
        assertThat(setCookie).contains("Max-Age=0");
        verifyNoInteractions(blacklistService);
    }

    @Test
    void logout_blacklistsAccessTokenForItsRemainingLifetime() {
        when(jwtService.getRemainingTime("access-token")).thenReturn(60_000L);
        MockHttpServletResponse response = new MockHttpServletResponse();

        controller.logout("refresh-token", "Bearer access-token", response);

        verify(authService).logout("refresh-token");
        verify(blacklistService).addToBlacklist("access-token", 60_000L);
    }

    @Test
    void logout_expiredAccessToken_isNotBlacklisted() {
        when(jwtService.getRemainingTime("access-token")).thenReturn(0L);
        MockHttpServletResponse response = new MockHttpServletResponse();

        controller.logout("refresh-token", "Bearer access-token", response);

        verify(authService).logout("refresh-token");
        verify(blacklistService, never()).addToBlacklist(any(), anyLong());
    }

    @Test
    void logout_nonBearerAuthorization_isNotBlacklisted() {
        MockHttpServletResponse response = new MockHttpServletResponse();

        controller.logout("refresh-token", "Basic dXNlcjpwYXNz", response);

        verify(authService).logout("refresh-token");
        verifyNoInteractions(blacklistService);
    }
}
