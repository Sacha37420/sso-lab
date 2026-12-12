import { Component, inject, OnInit, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { ApiService } from '../../core/api.service';

interface Department {
  id: number; name: string; description: string; member_count: number;
}

interface MeResponse {
  email: string; username: string; groups: string[];
  display_name: string; department: Department | null;
  registered_at: string; is_new: boolean;
}

@Component({
  selector: 'app-profile',
  standalone: true,
  imports: [DatePipe],
  templateUrl: './profile.component.html',
  styleUrl: './profile.component.scss',
})
export class ProfileComponent implements OnInit {
  private api = inject(ApiService);

  me      = signal<MeResponse | null>(null);
  loading = signal(true);
  error   = signal<string | null>(null);

  ngOnInit(): void {
    this.api.getMe().subscribe({
      next: (data) => {
        this.me.set(data as MeResponse);
        this.loading.set(false);
      },
      error: (err) => {
        this.loading.set(false);
        // 401/403 : l'API refuse ce compte (groupe requis, client) — le dire en clair.
        // `status` vaut 0 quand le serveur n'a pas répondu (réseau) : jamais « (0) ».
        this.error.set(err.status === 401 || err.status === 403
          ? "Accès refusé : votre compte n'est pas autorisé à utiliser cette application."
          : `Impossible de charger le profil (${err.status || 'réseau'})`);
      },
    });
  }
}
