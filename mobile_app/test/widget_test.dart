import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:vpadconnect_mobile/main.dart';

void main() {
  testWidgets('shows the home header and ordered pairing options on launch', (
    tester,
  ) async {
    await tester.pumpWidget(const VPadConnectApp());

    expect(find.text('VPADCONNECT'), findsOneWidget);
    expect(find.text('Download Windows\napp'), findsOneWidget);
    expect(find.text('github.com/ArvinNotDev/VPadConnect'), findsOneWidget);
    expect(find.text('This device name'), findsOneWidget);

    final scrollable = find.byType(Scrollable).first;
    await tester.scrollUntilVisible(
      find.text('Scan desktop QR code'),
      250,
      scrollable: scrollable,
    );
    expect(find.text('Scan desktop QR code'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('Enter details manually'),
      250,
      scrollable: scrollable,
    );
    expect(find.text('Enter details manually'), findsOneWidget);
    // PairingScreen starts a bounded UDP discovery scan on launch.
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 100));
  });
}
