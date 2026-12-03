package com.examassistant.auth.controller;

import com.examassistant.auth.DTO.*;
import com.examassistant.auth.entity.User;
import com.examassistant.auth.service.AuthService;
import com.examassistant.auth.service.RefreshTokenService;
import com.examassistant.auth.service.UserService;
import com.examassistant.auth.service.VkAuthService;
import com.examassistant.common.DTO.ApiError;
import com.examassistant.common.exception.InvalidTokenException;
import com.examassistant.security.service.JwtService;
import com.examassistant.security.service.TokenBlacklistService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.media.Content;
import io.swagger.v3.oas.annotations.media.Schema;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.responses.ApiResponses;
import io.swagger.v3.oas.annotations.tags.Tag;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseCookie;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;

@Tag(name = "Auth", description = "Endpoints for authentication")
@RestController
@RequiredArgsConstructor
@RequestMapping("/api/auth")
public class AuthController {
    private final AuthService authService;
    private final RefreshTokenService refreshTokenService;
    private final VkAuthService vkAuthService;
    private final JwtService jwtService;
    private final UserService userService;
    private final TokenBlacklistService blacklistService;

    @Operation(
            summary = "Register an user",
            description = "Returns auth response"
    )
    @ApiResponses(value = {
            @ApiResponse(responseCode = "201", description = "User registered"),
            @ApiResponse(responseCode = "400", description = "Bad request",
                    content = @Content(schema = @Schema(implementation = ApiError.class))),
            @ApiResponse(responseCode = "401", description = "Unauthorized",
                    content = @Content(schema = @Schema(implementation = ApiError.class))),
            @ApiResponse(responseCode = "409", description = "Conflict",
                    content = @Content(schema = @Schema(implementation = ApiError.class)))
    })
    @PostMapping("/register")
    public ResponseEntity<AuthResponse> register(@Valid @RequestBody RegisterRequest register, HttpServletResponse response) {
        AuthResponse auth = authService.register(register);
        String token = refreshTokenService.getToken(UUID.fromString(auth.getUserId()));

        ResponseCookie cookie = buildRefreshCookie(token, Duration.ofDays(7));
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());

        return ResponseEntity.status(HttpStatus.CREATED).body(auth);
    }

    @Operation(
            summary = "Login an user",
            description = "Returns auth response"
    )
    @ApiResponses(value = {
            @ApiResponse(responseCode = "200", description = "User logged in"),
            @ApiResponse(responseCode = "400", description = "Bad request",
                    content = @Content(schema = @Schema(implementation = ApiError.class))),
            @ApiResponse(responseCode = "401", description = "Unauthorized",
                    content = @Content(schema = @Schema(implementation = ApiError.class))),
            @ApiResponse(responseCode = "409", description = "Conflict",
                    content = @Content(schema = @Schema(implementation = ApiError.class)))
    })
    @PostMapping("/login")
    public ResponseEntity<AuthResponse> login(@Valid @RequestBody LoginRequest login, HttpServletResponse response) {
        AuthResponse auth = authService.login(login);
        String token = refreshTokenService.getToken(UUID.fromString(auth.getUserId()));

        ResponseCookie cookie = buildRefreshCookie(token, Duration.ofDays(7));
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());

        return ResponseEntity.ok(auth);

    }

    @Operation(
            summary = "Update a refresh token",
            description = "Returns auth response"
    )
    @ApiResponses(value = {
            @ApiResponse(responseCode = "200", description = "Token refreshed"),
            @ApiResponse(responseCode = "400", description = "Bad request",
                    content = @Content(schema = @Schema(implementation = ApiError.class))),
            @ApiResponse(responseCode = "401", description = "Unauthorized",
                    content = @Content(schema = @Schema(implementation = ApiError.class))),
            @ApiResponse(responseCode = "404", description = "Not found",
                    content = @Content(schema = @Schema(implementation = ApiError.class)))
    })
    @PostMapping("/refresh")
    public ResponseEntity<AuthResult> refresh(@CookieValue(name = "refresh_token", required = false) String refreshToken,
                                              HttpServletResponse response, @Value("${app.jwt.refresh-ttl-days}") int ttlDays) {
        if (refreshToken == null) {
            throw new InvalidTokenException("Refresh token is null");
        }
        IssuedTokens tokens = authService.refresh(refreshToken);

        ResponseCookie cookie = buildRefreshCookie(tokens.getRefreshToken(), Duration.ofDays(ttlDays));
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());

        return ResponseEntity.ok(new AuthResult(tokens.getAccessToken()));
    }

    @Operation(
            summary = "Logout an user",
            description = "Returns auth response"
    )
    @ApiResponses(value = {
            @ApiResponse(responseCode = "204", description = "User logged out"),
            @ApiResponse(responseCode = "400", description = "Bad request",
                    content = @Content(schema = @Schema(implementation = ApiError.class))),
            @ApiResponse(responseCode = "401", description = "Unauthorized",
                    content = @Content(schema = @Schema(implementation = ApiError.class)))
    })
    @PostMapping("/logout")
    public ResponseEntity<Void> logout(
            @CookieValue(name = "refresh_token", required = false) String refreshToken,
            @RequestHeader(value = "Authorization", required = false) String authHeader,
            HttpServletResponse response) {

        if (refreshToken == null) {
            throw new InvalidTokenException("Refresh token is null");
        }
        authService.logout(refreshToken);

        if (authHeader != null && authHeader.startsWith("Bearer ")) {
            String accessToken = authHeader.substring(7);
            long remainingMillis = jwtService.getRemainingTime(accessToken);

            if (remainingMillis > 0) {
                blacklistService.addToBlacklist(accessToken, remainingMillis);
            }
        }

        ResponseCookie cookie = clearRefreshCookie();

        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());
        return ResponseEntity.noContent().build();
    }

    @Operation(
            summary = "Callback for vk",
            description = "Returns a map of personal data"
    )
    @ApiResponses(value = {
            @ApiResponse(responseCode = "200", description = "User logged out"),
            @ApiResponse(responseCode = "401", description = "Unauthorized",
                    content = @Content(schema = @Schema(implementation = ApiError.class)))
    })
    @PostMapping("/vk/callback")
    public ResponseEntity<Map<String, Object>> vkCallback(
            @RequestBody VkCallbackRequest request,
            HttpServletResponse response) {

        VkUserInfoResponse vkInfo = vkAuthService.authenticate(
                request.getCode(), request.getCodeVerifier(),
                request.getDeviceId(), request.getState());

        User user = userService.findOrCreateByVk(vkInfo.getUser());

        String accessToken  = jwtService.generate(user.getUserId(), user.getEmail());
        String refreshToken = refreshTokenService.create(user.getUserId());

        ResponseCookie cookie = buildRefreshCookie(refreshToken, Duration.ofDays(7));
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("accessToken", accessToken);
        body.put("email",       user.getEmail());
        body.put("firstName",   user.getFirstName());
        body.put("lastName",    user.getLastName());
        return ResponseEntity.ok(body);
    }
    private ResponseCookie buildRefreshCookie(String token, Duration maxAge) {
        return ResponseCookie.from("refresh_token", token)
                .httpOnly(true)
                .secure(true)
                .path("/api/auth")
                .maxAge(maxAge)
                .sameSite("Strict")
                .build();
    }

    private ResponseCookie clearRefreshCookie() {
        return buildRefreshCookie("", Duration.ZERO);
    }
}
