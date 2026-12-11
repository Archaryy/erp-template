from .models import CompanyProfile

def company(request):
    return {"company": CompanyProfile.load()}