from django.db import models


class Department(models.Model):
    name = models.CharField(max_length=100, unique= True)
    description = models.TextField(max_length=250, blank=True)
    is_active = models.BooleanField(default=True)
    
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

class Position(models.Model):
    title = models.CharField(max_length=100)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="positions")
    description = models.TextField(max_length=250, blank=True)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["department__name", "title"]
        constraints = [
            models.UniqueConstraint(
                fields=["department", "title"],
                name="unique_position_per_department",
            )
        ]
    
    def __str__(self):
        return f"{self.title} ({self.department})"