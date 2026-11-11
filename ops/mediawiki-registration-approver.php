<?php
/** Limit the registration service account to removing the pending group. */
if ( !defined( 'MEDIAWIKI' ) ) {
    exit;
}

$wgGroupPermissions['registration-approver'] = [
    'read' => true,
    'writeapi' => true,
    'userrights' => false,
];
$wgRevokePermissions['registration-approver'] = array_fill_keys( [
    'edit', 'createpage', 'createtalk', 'upload', 'move', 'delete', 'protect',
    'block', 'userrights', 'editinterface', 'editusercss', 'edituserjs',
], true );
$wgAddGroups['registration-approver'] = [];
$wgRemoveGroups['registration-approver'] = [ 'pending' ];
$wgGroupsAddToSelf['registration-approver'] = [];
$wgGroupsRemoveFromSelf['registration-approver'] = [];

// This grant permits the write API, while the account's group restricts the operation.
$wgGrantPermissions['sffwiki-approve-pending'] = [ 'read' => true, 'writeapi' => true ];
$wgGrantPermissionGroups['sffwiki-approve-pending'] = 'administration';
