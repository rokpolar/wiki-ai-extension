<?php
// Load from LocalSettings.php after the installed Cargo/PageForms extensions.
// IDs are fixed. Never reinterpret pages from an occupied namespace.
if ( isset( $wgExtraNamespaces[118] ) && $wgExtraNamespaces[118] !== '초안' ) {
    throw new RuntimeException( 'Namespace 118 is already allocated' );
}
if ( isset( $wgExtraNamespaces[119] ) && $wgExtraNamespaces[119] !== '초안토론' ) {
    throw new RuntimeException( 'Namespace 119 is already allocated' );
}
$wgExtraNamespaces[118] = '초안';
$wgExtraNamespaces[119] = '초안토론';
$wgNamespaceAliases['Draft'] = 118;
$wgNamespaceAliases['Draft_talk'] = 119;
$wgNamespacesWithSubpages[118] = true;
$wgNamespacesToBeSearchedDefault[118] = false;
$wgNamespacesToBeSearchedDefault[119] = false;
// Shared drafts are readable like other wiki pages. Existing edit rights apply.
// Cargo is a derived index. Only published main-namespace pages enter it.
