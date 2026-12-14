"""Shared assertion adapters for the PR #962 deep statement reclaim."""
def eqs(t,*p):
 for a,b in p: t.assertEqual(a(),b())
def eqs3(t,*p):
 for a,b,c in p: t.assertEqual(a(),b(),c())
def gt(t,*p):
 for a,b in p: t.assertGreater(a(),b())
def ins(t,*p):
 for a,b in p: t.assertIn(a(),b())
def notin(t,*p):
 for a,b in p: t.assertNotIn(a(),b())
def tru(t,*p):
 for a in p: t.assertTrue(a())
