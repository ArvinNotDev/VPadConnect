import 'package:material_ui/material_ui.dart';

/// Shared visual tokens for the Flutter companion.
///
/// Keep screen-level styling aligned with the controller surface so the app
/// feels like one product rather than a collection of separate tools.
abstract final class AppTheme {
  static const Color background = Color(0xFF090E17);
  static const Color surface = Color(0xFF131D2B);
  static const Color elevated = Color(0xFF1B293D);
  static const Color outline = Color(0xFF34465E);
  static const Color primary = Color(0xFF94B9FF);
  static const Color cyan = Color(0xFF54D6D0);
  static const Color success = Color(0xFF63E5A3);
  static const Color warning = Color(0xFFF0BA72);
  static const Color danger = Color(0xFFFF7B86);
  static const Color text = Color(0xFFEAF2FF);
  static const Color muted = Color(0xFF9BAFC9);
  static const Color subtle = Color(0xFF7186A2);
  static const Color navigation = Color(0xFF0D1523);

  static const double contentMaxWidth = 760;
  static const double cardRadius = 20;
  static const double controlRadius = 16;

  static const TextStyle pageTitle = TextStyle(
    color: text,
    fontSize: 30,
    height: 1.12,
    fontWeight: FontWeight.w900,
    letterSpacing: -0.8,
  );

  static const TextStyle eyebrow = TextStyle(
    color: cyan,
    fontSize: 9,
    fontWeight: FontWeight.w900,
    letterSpacing: 1.7,
  );

  static const TextStyle sectionTitle = TextStyle(
    color: muted,
    fontSize: 10,
    fontWeight: FontWeight.w900,
    letterSpacing: 1.4,
  );

  static final ThemeData dark = ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    colorScheme: ColorScheme.fromSeed(
      seedColor: primary,
      brightness: Brightness.dark,
    ).copyWith(
      primary: primary,
      onPrimary: const Color(0xFF07101F),
      secondary: cyan,
      surface: surface,
      onSurface: text,
      outline: outline,
      error: danger,
    ),
    scaffoldBackgroundColor: background,
    cardColor: surface,
    dividerColor: outline,
    appBarTheme: const AppBarTheme(
      backgroundColor: background,
      foregroundColor: text,
      elevation: 0,
      centerTitle: false,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: elevated,
      hintStyle: const TextStyle(color: muted),
      labelStyle: const TextStyle(color: muted),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 16),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(controlRadius),
        borderSide: const BorderSide(color: outline),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(controlRadius),
        borderSide: const BorderSide(color: outline),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(controlRadius),
        borderSide: const BorderSide(color: primary, width: 1.4),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      height: 72,
      backgroundColor: navigation,
      indicatorColor: primary.withValues(alpha: 0.16),
      iconTheme: WidgetStateProperty.resolveWith(
        (states) => IconThemeData(
          color: states.contains(WidgetState.selected) ? primary : muted,
        ),
      ),
      labelTextStyle: WidgetStateProperty.resolveWith(
        (states) => TextStyle(
          fontSize: 11,
          fontWeight: states.contains(WidgetState.selected)
              ? FontWeight.w700
              : FontWeight.w500,
          color: states.contains(WidgetState.selected) ? primary : muted,
        ),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: primary,
        foregroundColor: const Color(0xFF07101F),
        minimumSize: const Size(48, 52),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(controlRadius),
        ),
        textStyle: const TextStyle(fontWeight: FontWeight.w800),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: text,
        minimumSize: const Size(48, 50),
        side: const BorderSide(color: outline),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(controlRadius),
        ),
      ),
    ),
  );
}
