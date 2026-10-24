<?php
/** Revision/hash-bound operational migration. No product research/publication bypass. */
use MediaWiki\CommentStore\CommentStoreComment;
use MediaWiki\Content\ContentHandler;
use MediaWiki\Maintenance\Maintenance;
use MediaWiki\Revision\SlotRecord;
use MediaWiki\StubObject\StubGlobalUser;
use MediaWiki\Title\Title;
use MediaWiki\User\User;

require_once '/var/www/html/maintenance/Maintenance.php';

class ApplyReviewWikiMigration extends Maintenance {
    public function __construct() {
        parent::__construct();
        $this->addDescription('Apply scoped review migration with per-page compare-and-swap.');
        $this->addOption('apply', 'Write after dry-run review', false, false);
    }

    public function execute() {
        $manifest = json_decode($this->getStdin(Maintenance::STDIN_ALL), true, 512, JSON_THROW_ON_ERROR);
        if (($manifest['version'] ?? null) !== 1) {
            $this->fatalError('Unsupported migration manifest');
        }
        $policy = ['대문', 'Sffwiki:소개', 'Sffwiki:개인정보처리방침', 'Sffwiki:면책 조항'];
        $fixtures = ['테스트', 'TestCPU', 'Testcpu2', 'TestDRAM', '테스트 메인보드', 'TestGPU', 'TestMotherboard', 'TestPSU', 'TestCPU쿨러', 'TestSSD', 'TestFan', 'TestMonitor', 'TestLaptop', 'TestMiniPC', 'TestTabletPC', 'Test잡템'];
        $templates = ['틀:Case', '틀:CPU', '틀:GPU', '틀:DRAM', '틀:SSD', '틀:HDD', '틀:Motherboard', '틀:PSU', '틀:CPU쿨러', '틀:Fan', '틀:잡템'];
        $allowed = ['policy' => $policy, 'fixture_state' => $fixtures, 'templatedata' => $templates];
        $user = User::newSystemUser(User::MAINTENANCE_SCRIPT_USER, ['steal' => true]);
        StubGlobalUser::setUser($user);
        $prepared = [];
        foreach ($manifest['changes'] as $change) {
            if (!in_array($change['title'], $allowed[$change['operation_kind']] ?? [], true)) {
                $this->fatalError('Out-of-scope migration title');
            }
            foreach (['before', 'after'] as $key) {
                if (!hash_equals($change[$key . '_sha256'], hash('sha256', $change[$key]))) {
                    $this->fatalError('Manifest hash mismatch');
                }
            }
            $title = Title::newFromText($change['title']);
            $page = $this->getServiceContainer()->getWikiPageFactory()->newFromTitle($title);
            $updater = $page->newPageUpdater($user);
            $parent = $updater->grabParentRevision();
            $current = $parent ? $parent->getContent(SlotRecord::MAIN)->getText() : '';
            $currentId = $parent ? $parent->getId() : 0;
            if (hash('sha256', $current) === $change['after_sha256']) {
                $this->output(json_encode(['title' => $change['title'], 'revision_id' => $currentId, 'status' => 'unchanged'], JSON_UNESCAPED_UNICODE) . "\n");
                continue;
            }
            if ($currentId !== $change['base_revision_id'] || hash('sha256', $current) !== $change['before_sha256'] || $page->getId() !== $change['page_id']) {
                $this->fatalError('Revision/hash conflict: ' . $change['title']);
            }
            $prepared[] = [$change, $title, $updater];
        }
        foreach ($prepared as [$change, $title, $updater]) {
            if (!$this->hasOption('apply')) {
                $this->output(json_encode(['title' => $change['title'], 'status' => 'would_apply', 'base_revision_id' => $change['base_revision_id']], JSON_UNESCAPED_UNICODE) . "\n");
                continue;
            }
            $updater->setContent(SlotRecord::MAIN, ContentHandler::makeContent($change['after'], $title));
            $revision = $updater->saveRevision(CommentStoreComment::newUnsavedComment('2026-10 review: ' . $change['reason']), EDIT_FORCE_BOT);
            if (!$updater->getStatus()->isOK() || !$revision) {
                $this->fatalError('Wiki save failed: ' . $change['title']);
            }
            $this->output(json_encode(['title' => $change['title'], 'revision_id' => $revision->getId(), 'base_revision_id' => $change['base_revision_id'], 'sha256' => $change['after_sha256'], 'status' => 'applied'], JSON_UNESCAPED_UNICODE) . "\n");
        }
        return true;
    }
}
$maintClass = ApplyReviewWikiMigration::class;
require_once RUN_MAINTENANCE_IF_MAIN;
