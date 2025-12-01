from django.db import models

class RegexPattern(models.Model):
    chave = models.CharField(max_length=200)
    padrao = models.TextField()

    def __str__(self):
        return self.chave
