'Offline tests for credential-free guest SSH command validation.\n\nThese tests never open a socket, spawn a shell or contact a guest. Host key\nfailure, timeout and injection are exercised as construction/validation cases.\n'
import json; import unittest; from canopy_features.mint import ssh_noninteractive as ssh; from tests.test_c100_mint_rows_support import branch, each, setitem, withall
HOST = 'mint-guest.local'
def built(subcommand='preflight', **kwargs): return ssh.build_ssh_command(HOST, subcommand, **kwargs)
def without_option(argv, key):
    prefix = key + '='; out = []; i = 0
    while i < len(argv):
        token = argv[i]
        if token == '-o' and i + 1 < len(argv) and argv[i + 1].startswith(prefix): i += 2; continue
        if token.startswith('-o') and token[2:].startswith(prefix): i += 1; continue
        out.append(token); i += 1
    return out
def with_option(argv, key, value):
    prefix = key + '='; out = []; i = 0
    while i < len(argv):
        token = argv[i]
        if token == '-o' and i + 1 < len(argv) and argv[i + 1].startswith(prefix): out.extend(('-o', prefix + value)); i += 2; continue
        if token.startswith('-o') and token[2:].startswith(prefix): out.append('-o' + prefix + value); i += 1; continue
        out.append(token); i += 1
    return out
def replace_token(argv, old, new): return [new if token == old else token for token in argv]
if __name__ == '__main__': unittest.main()
ROWS = (
    ('BuilderTests.test_build_uses_only_safe_argv_shape', lambda t: each(t, ssh.ALLOWED_SUBCOMMANDS, lambda t, sub: withall(t, (t.subTest(subcommand=sub),), lambda t: ((argv := built(sub)), t.assertEqual(argv[0], 'ssh'), t.assertIn('BatchMode=yes', argv), t.assertIn('StrictHostKeyChecking=yes', argv), t.assertIn('UserKnownHostsFile=' + ssh.KNOWN_HOSTS_PATH, argv), t.assertTrue(any((a.startswith('ConnectTimeout=') for a in argv))), t.assertEqual(argv[-2:], [ssh.GUEST_SCRIPT, sub]))))),
    ('BuilderTests.test_builder_rejects_unsafe_host', lambda t: each(t, ('', '-evil', 'a;b', 'user@host', 'host name', 'x' * 300, None, 7), lambda t, host: withall(t, (t.subTest(host=host),), lambda t: withall(t, (t.assertRaises(ValueError),), lambda t: ssh.build_ssh_command(host, 'preflight'))))),
    ('BuilderTests.test_builder_rejects_unlisted_subcommand', lambda t: each(t, ('', 'rm -rf /', '../script', 'preflight;id', None), lambda t, sub: withall(t, (t.subTest(subcommand=sub),), lambda t: withall(t, (t.assertRaises(ValueError),), lambda t: ssh.build_ssh_command(HOST, sub))))),
    ('BuilderTests.test_builder_rejects_bad_timeout_and_known_hosts', lambda t: (each(t, (0, -1, ssh.MAX_CONNECT_TIMEOUT + 1, '10', True, None), lambda t, timeout: withall(t, (t.subTest(timeout=timeout),), lambda t: withall(t, (t.assertRaises(ValueError),), lambda t: ssh.build_ssh_command(HOST, 'preflight', timeout=timeout)))), each(t, ('/dev/null', 'relative/path', '/etc/x;y', None, ''), lambda t, path: withall(t, (t.subTest(known_hosts=path),), lambda t: withall(t, (t.assertRaises(ValueError),), lambda t: ssh.build_ssh_command(HOST, 'preflight', known_hosts=path)))))),
    ('BuilderTests.test_timeout_boundary_is_accepted', lambda t: ((argv := built(timeout=ssh.MAX_CONNECT_TIMEOUT)), t.assertEqual(ssh.validate_ssh_command(argv)['connect_timeout_seconds'], ssh.MAX_CONNECT_TIMEOUT))),
    ('ValidatorSafeTests.test_safe_roundtrip_for_every_subcommand', lambda t: each(t, ssh.ALLOWED_SUBCOMMANDS, lambda t, sub: withall(t, (t.subTest(subcommand=sub),), lambda t: ((report := ssh.validate_ssh_command(built(sub))), t.assertEqual(report['status'], 'SAFE'), t.assertEqual(report['reasons'], []), t.assertTrue(report['binary_checked']), t.assertTrue(report['destination_valid']), t.assertTrue(report['non_interactive']), t.assertEqual(report['host_key_verification'], 'required'), t.assertEqual(report['connect_timeout_seconds'], ssh.DEFAULT_TIMEOUT), t.assertTrue(report['remote_command_allowed']), t.assertTrue(report['credential_free']))))),
    ('ValidatorSafeTests.test_host_allowlist_is_exact', lambda t: (t.assertEqual(ssh.validate_ssh_command(built(), allowed_hosts={HOST})['status'], 'SAFE'), (report := ssh.validate_ssh_command(built(), allowed_hosts={'other.local'})), t.assertEqual(report['status'], 'BLOCKED'), t.assertTrue(any(('allowlist' in r for r in report['reasons']))))),
    ('ValidatorSafeTests.test_validation_is_pure_and_deterministic', lambda t: ((first := ssh.validate_ssh_command(built())), (second := ssh.validate_ssh_command(built())), t.assertEqual(first, second), t.assertFalse(hasattr(ssh, 'subprocess')), t.assertFalse(hasattr(ssh, 'socket')))),
    ('ValidatorSafeTests.test_malformed_shapes_are_blocked_without_raising', lambda t: each(t, (None, '', [], ['ssh'], [1, 2], ['ssh', object()]), lambda t, argv: withall(t, (t.subTest(argv=argv),), lambda t: ((report := ssh.validate_ssh_command(argv)), t.assertEqual(report['status'], 'BLOCKED'), t.assertTrue(report['reasons']))))),
    ('HostKeyTests.test_host_key_failure_cannot_be_bypassed', lambda t: ((base := built()), (variants := {'missing': without_option(base, 'StrictHostKeyChecking'), 'no': with_option(base, 'StrictHostKeyChecking', 'no'), 'accept_new': with_option(base, 'StrictHostKeyChecking', 'accept-new'), 'off': with_option(base, 'StrictHostKeyChecking', 'off'), 'ask': with_option(base, 'StrictHostKeyChecking', 'ask'), 'known_hosts_dev_null': with_option(base, 'UserKnownHostsFile', '/dev/null'), 'known_hosts_unpinned': without_option(base, 'UserKnownHostsFile')}), each(t, variants.items(), lambda t, name, argv: withall(t, (t.subTest(variant=name),), lambda t: ((report := ssh.validate_ssh_command(argv)), t.assertEqual(report['status'], 'BLOCKED', name), t.assertTrue(any(('host key' in r.lower() for r in report['reasons'])), name), t.assertNotEqual(report['host_key_verification'], 'required')))))),
    ('HostKeyTests.test_safe_construction_keeps_strict_host_key_checking', lambda t: (t.assertIn('StrictHostKeyChecking=yes', built()), t.assertEqual(ssh.validate_ssh_command(built())['host_key_verification'], 'required'))),
    ('TimeoutTests.test_bad_timeout_is_blocked', lambda t: ((base := built()), (variants := {'missing': without_option(base, 'ConnectTimeout'), 'nonnumeric': with_option(base, 'ConnectTimeout', 'abc'), 'zero': with_option(base, 'ConnectTimeout', '0'), 'negative': with_option(base, 'ConnectTimeout', '-1'), 'above_bound': with_option(base, 'ConnectTimeout', str(ssh.MAX_CONNECT_TIMEOUT + 1)), 'huge': with_option(base, 'ConnectTimeout', '999999999')}), each(t, variants.items(), lambda t, name, argv: withall(t, (t.subTest(variant=name),), lambda t: ((report := ssh.validate_ssh_command(argv)), t.assertEqual(report['status'], 'BLOCKED', name), t.assertTrue(any(('timeout' in r.lower() for r in report['reasons'])), name)))))),
    ('TimeoutTests.test_custom_lower_bound_is_enforced', lambda t: ((argv := built(timeout=12)), t.assertEqual(ssh.validate_ssh_command(argv, max_timeout=10)['status'], 'BLOCKED'), t.assertEqual(ssh.validate_ssh_command(argv, max_timeout=12)['status'], 'SAFE'))),
    ('InjectionTests.test_injection_vectors_are_blocked', lambda t: ((base := built()), (cases := {'shell_wrapper': ['sh', '-c', 'ssh ' + HOST], 'sshpass': ['sshpass', '-p', 'secret'] + base[1:], 'host_semicolon': replace_token(base, HOST, HOST + '; rm -rf /'), 'host_newline': replace_token(base, HOST, HOST + '\nid'), 'host_nul': replace_token(base, HOST, HOST + '\x00id'), 'host_dash': replace_token(base, HOST, '-evil-host'), 'command_semicolon': replace_token(base, 'preflight', 'preflight; rm -rf /'), 'command_substitution': replace_token(base, 'preflight', '$(id)'), 'command_backtick': replace_token(base, 'preflight', '`id`'), 'command_pipe': replace_token(base, 'preflight', 'preflight|id'), 'extra_remote_token': base + ['&&', 'echo', 'pwned'], 'arbitrary_remote_script': replace_token(base, ssh.GUEST_SCRIPT, '/bin/sh')}), each(t, cases.items(), lambda t, name, argv: withall(t, (t.subTest(vector=name),), lambda t: ((report := ssh.validate_ssh_command(argv)), t.assertEqual(report['status'], 'BLOCKED', name), t.assertTrue(report['reasons'])))))),
    ('InjectionTests.test_credential_and_exec_options_are_blocked', lambda t: ((base := built()), (host_index := base.index(HOST)), (cases := {'identity_file': base[:host_index] + ['-i', '/secret/key'] + base[host_index:], 'config_file': base[:host_index] + ['-F', '/tmp/evil'] + base[host_index:], 'agent_forward': base[:host_index] + ['-A'] + base[host_index:], 'proxy_command': base[:host_index] + ['-o', 'ProxyCommand=/bin/sh -c id'] + base[host_index:], 'local_command': base[:host_index] + ['-o', 'LocalCommand=id'] + base[host_index:], 'joined_identity': base[:host_index] + ['-oIdentityFile=/secret/key'] + base[host_index:]}), each(t, cases.items(), lambda t, name, argv: withall(t, (t.subTest(vector=name),), lambda t: ((report := ssh.validate_ssh_command(argv)), t.assertEqual(report['status'], 'BLOCKED', name), t.assertFalse(report['credential_free'], name)))))),
    ('InjectionTests.test_credential_environment_is_blocked_and_never_echoed', lambda t: each(t, ('SSH_ASKPASS', 'SSH_AUTH_SOCK', 'CANOPY_SSH_PASSWORD'), lambda t, name: withall(t, (t.subTest(env=name),), lambda t: ((report := ssh.validate_ssh_command(built(), env={name: 's3cr3t'})), t.assertEqual(report['status'], 'BLOCKED'), t.assertFalse(report['credential_free']), (serialized := json.dumps(report)), t.assertNotIn('s3cr3t', serialized), t.assertNotIn(name, serialized), t.assertNotIn(HOST, serialized), t.assertNotIn(ssh.GUEST_SCRIPT, serialized))))),
    ('InjectionTests.test_report_never_echoes_argv_tokens', lambda t: ((report := ssh.validate_ssh_command(built(), allowed_hosts={'other.local'})), (serialized := json.dumps(report)), t.assertNotIn(HOST, serialized), t.assertNotIn(ssh.GUEST_SCRIPT, serialized), t.assertNotIn('BatchMode=yes', serialized))),
)
class MintRowTests(unittest.TestCase):
    def test_option_may_be_joined_or_separated(self):
        argv = built()
        joined = []
        i = 0
        while i < len(argv):
            if argv[i] == '-o' and i + 1 < len(argv):
                joined.append('-o' + argv[i + 1])
                i += 2
                continue
            joined.append(argv[i])
            i += 1
        self.assertEqual(ssh.validate_ssh_command(joined)['status'], 'SAFE')
    def test_all_rows(self):
        for label, run in ROWS:
            with self.subTest(label=label): self.setUp(); run(self)

if __name__ == "__main__": unittest.main()
