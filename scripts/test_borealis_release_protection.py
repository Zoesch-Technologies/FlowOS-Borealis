import copy,unittest
from check_borealis_release_protection import validate,BRANCH,ENV
class Protection(unittest.TestCase):
    def setUp(self):
        self.ref='refs/heads/'+BRANCH
        self.branch={'name':BRANCH,'protected':True}
        self.env={'name':ENV,'deployment_branch_policy':{'custom_branch_policies':True,'protected_branches':False},'protection_rules':[{'type':'required_reviewers','reviewers':[{'type':'User'}]}],'can_admins_bypass':False}
        self.policies={'total_count':1,'branch_policies':[{'name':BRANCH,'type':'branch'}]}
    def check(self):validate(self.ref,self.branch,self.env,self.policies)
    def test_valid(self):self.check()
    def test_wrong_ref(self):
        self.ref='refs/heads/main';self.assertRaises(ValueError,self.check)
    def test_unprotected(self):
        self.branch['protected']=False;self.assertRaises(ValueError,self.check)
    def test_wrong_environment(self):
        self.env['name']='other';self.assertRaises(ValueError,self.check)
    def test_no_reviewer(self):
        self.env['protection_rules']=[];self.assertRaises(ValueError,self.check)
    def test_empty_reviewer(self):
        self.env['protection_rules'][0]['reviewers']=[];self.assertRaises(ValueError,self.check)
    def test_admin_bypass(self):
        self.env['can_admins_bypass']=True;self.assertRaises(ValueError,self.check)
    def test_missing_admin_flag(self):
        del self.env['can_admins_bypass'];self.assertRaises(ValueError,self.check)
    def test_additional_policy(self):
        self.policies['total_count']=2;self.assertRaises(ValueError,self.check)
    def test_tag_not_branch(self):
        self.policies['branch_policies'][0]['type']='tag';self.assertRaises(ValueError,self.check)
    def test_wildcard(self):
        self.policies['branch_policies'][0]['name']='borealis-*';self.assertRaises(ValueError,self.check)
    def test_noncustom(self):
        self.env['deployment_branch_policy']['custom_branch_policies']=False;self.assertRaises(ValueError,self.check)
if __name__=='__main__':unittest.main(verbosity=2)
