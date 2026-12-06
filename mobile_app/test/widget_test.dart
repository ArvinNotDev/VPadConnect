import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:vpadconnect_mobile/main.dart';

void main() {
  testWidgets('shows QR and manual pairing options on launch', (tester) async {
    await tester.pumpWidget(const VPadConnectApp());

    expect(find.text('Need the Windows app?'), findsOneWidget);
    expect(
      find.text(
        'If you do not have VPadConnect for Windows, download the latest version from GitHub.',
      ),
      findsOneWidget,
    );

    await tester.scrollUntilVisible(
      find.text('Scan desktop QR code'),
      250,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('Scan desktop QR code'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('Enter details manually'),
      250,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('Enter details manually'), findsOneWidget);
    // PairingScreen starts a bounded UDP discovery scan on launch.
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 100));
  });
}
